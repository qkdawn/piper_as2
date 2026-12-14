"""Local control plane for read-only capture. One transport per session."""

from contextlib import ExitStack
import gc
from ipaddress import IPv4Address
import json
import psutil
import subprocess
import sys
import socket
import threading
import time
from worker_io import launch, read_lines, stop_worker
from queue import Empty
from .schema import CLOUD, root
from .collector import Capture, NORMAL, load_peers, CACHE, INTERNAL, LASER_IMU
from .adapters import RTC, BRIDGE, VIDEO_KEY, RTCSource, BridgeSource, RECORDABLE
from .record import Recorder
from .transport import interface_for

BODY_TOPICS = {"rt/lf/lowstate", "rt/lf/sportmodestate"}


STREAM_NAMES = {
    CLOUD: "雷达点云", LASER_IMU: "雷达 IMU",
    "rt/lf/lowstate": "关节状态", "rt/lf/sportmodestate": "运动状态",
}


def stream_health(rows, wanted, body_only):
    """Only the selected task inputs gate readiness. Keep partial previews visible."""
    required = wanted & (BODY_TOPICS if body_only else {CLOUD, LASER_IMU})
    observed = {row["topic"]: row for row in rows}
    checks = {}
    for topic in sorted(required):
        row = observed.get(topic, {})
        if not row.get("frames"):
            reason = "等待首帧"
        elif not row.get("fresh"):
            reason = "数据中断"
        elif topic == CLOUD and not row.get("sample", {}).get("valid_points"):
            reason = "无有效点"
        elif not row["valid_run"] and row.get("issues"):
            reason = "、".join(row["issues"])
        elif row["valid_run"] < 2:
            reason = "等待连续帧"
        else:
            reason = ""
        checks[STREAM_NAMES[topic]] = reason
    return checks


def check_wifi_route(source, robot):
    """Match the launcher's read-only check even when bridge is started via the UI."""
    if sys.platform != "win32":
        return
    command = f"""
    $ip=Get-NetIPAddress -IPAddress {IPv4Address(source)} -AddressState Preferred -ErrorAction Stop
    $route=Get-NetRoute -PolicyStore ActiveStore -DestinationPrefix {INTERNAL}/32 -ErrorAction Stop
    if ($route.Count -gt 1 -or $route.InterfaceIndex -ne $ip.InterfaceIndex -or
        $route.NextHop -ne '{IPv4Address(robot)}') {{ exit 1 }}
    """
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if result.returncode:
        raise RuntimeError(f"无线 DDS 路由未就绪，请核对 {source} 经 {robot} 到 {INTERNAL}/32 的路由。")


def bridge_checks(args, options):
    """Do not start DDS or change routes while diagnosing the local relay."""
    kind = args[args.index("--kind") + 1] if "--kind" in args else "dds"
    binary = "zenoh-bridge-" + kind + (".exe" if sys.platform == "win32" else "")
    checks = {}
    if "--wired" not in args:
        if "--robot" in args:
            checks["无线设备"] = ""
            try:
                interface_for(options["wifi"]["ip"])
            except RuntimeError:
                checks["无线设备"] = "Wi-Fi 地址已更改，请重启工作台"
        elif "rtc" in options and "wifi" in options:
            try:
                check_wifi_route(options["wifi"]["ip"], options["rtc"]["robot"])
                checks["无线 DDS 路由"] = ""
            except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
                checks["无线 DDS 路由"] = str(exc) if isinstance(exc, RuntimeError) else "无法查询本机路由"
        trace = args[args.index("--trace") + 1] if "--trace" in args else CACHE / "jetson-current.txt"
        try:
            peers = load_peers(trace)
        except (OSError, UnicodeError):
            peers = []
        checks["设备发现记录"] = "" if peers else "请通过有线连接刷新设备发现记录"
    installed = (root / ".cache/zenoh" / (kind + "-release") / binary).is_file()
    checks["本机 Zenoh 桥"] = "" if installed else "请安装已锁定版本的 Zenoh 桥接程序"
    with socket.socket() as sock:
        sock.settimeout(1)
        occupied = sock.connect_ex(("127.0.0.1", 7447)) == 0
    checks["本机端口 7447"] = "已被占用，请使用外部桥接模式" if occupied else ""
    return checks


def onboard_tunnel(address, stop):
    """Forward only the on-board loopback DDS bridge, never a browser-provided host."""
    interface_for(address)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    args = [
        "ssh.exe", "-T", "-b", str(IPv4Address(address)),
        "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "ForwardAgent=no",
        "-o", "ConnectTimeout=5", "-o", "ExitOnForwardFailure=yes",
        "-o", "ServerAliveInterval=3", "-o", "ServerAliveCountMax=2",
        "-L", f"127.0.0.1:{port}:127.0.0.1:7447", "as2-edu",
        "echo AS2_FORWARD_READY && exec cat >/dev/null",
    ]
    child = launch(args, stderr=subprocess.DEVNULL)
    try:
        lines = read_lines(child.stdout)
        deadline = time.monotonic() + 8
        while not stop.is_set() and time.monotonic() < deadline:
            try:
                line = lines.get(timeout=.1)
            except Empty:
                continue
            if line is None:
                break
            if line.strip() == b"AS2_FORWARD_READY":
                return child, f"tcp/127.0.0.1:{port}"
        raise RuntimeError("机载 SSH 未就绪，请检查网线、设备配对和端口转发权限")
    except BaseException:
        stop_worker(child, timeout=1)
        raise


def relay_report(opts):
    if opts["endpoint"] != "tcp/127.0.0.1:7447" or opts["namespace"] != "as2":
        return {}
    try:
        data = json.loads((CACHE / "relay.json").read_text(encoding="utf8"))
        if abs(time.time() - data["time"]) < 3 and data["kind"] == opts["kind"]:
            return data
    except (OSError, ValueError, KeyError):
        pass
    return {}


def topic_rows(adapter, wanted, body_only, relay, now):
    """Build one consistent preview from discovery and the latest selected samples."""
    rows = []
    cloud = picture = None
    pauses = relay.get("cloud_pauses", getattr(adapter, "pauses", None))
    for t, endpoints, meta in sorted(adapter.topics(relay)):
        supported = meta["supported"] and (not body_only or t in BODY_TOPICS)
        selected = t in wanted and supported
        row = dict(meta, topic=t, selected=selected, supported=supported,
                   recordable=t in RECORDABLE and adapter.records_cdr,
                   publishers=sorted({p["process"] for p in endpoints}),
                   qos=[p["qos"] for p in endpoints], frames=0, hz=0, mbps=0, fresh=False)
        rows.append(row)
        if not selected or t not in adapter.metrics:
            continue
        row.update(adapter.metrics[t].report(now, row["present"] and adapter.ready))
        if t == CLOUD and pauses is not None:
            row["preview_pauses"] = pauses
        if row["fresh"]:
            if t in adapter.clouds and (not cloud or t == CLOUD):
                cloud = (t, *adapter.clouds[t])
            if t == VIDEO_KEY:
                picture = adapter.picture
    return rows, cloud, picture


class Center:
    def __init__(self, options):
        self.options = options
        self.control = threading.Lock()
        self.state_lock = threading.Lock()
        self.thread = None
        self.end = threading.Event()
        self.recorder = Recorder()
        self.selected = set()
        self.set_idle()

    def set_idle(self, error="", checks=None):
        with self.state_lock:
            self.state = {"source": "", "rows": [], "status": "offline", "error": error, "checks": checks or {}}
            self.cloud = None
            self.picture = None

    def snapshot(self):
        with self.state_lock:
            result = dict(self.state)
        if result.get("updated") and time.perf_counter() - result["updated"] > 2:
            result.update(rows=[], status="offline", checks={}, error="采集端无响应")
        settings = {
            k: {
                a: b
                for a, b in opts.items()
                if a in ("ip", "robot", "endpoint", "namespace", "domain", "kind")
            }
            for k, opts in self.options.items()
        }
        managed = self.options.get("bridge", {}).get("managed", [])
        return dict(result, sources=list(self.options),
                    wireless_bridge="--robot" in managed, settings=settings, record=self.recorder.status(),
                    body_option=bool(managed and "--topics" not in managed and "--wired" not in managed))

    def bridge_lowstate(self):
        """Expose only the latest wireless bridge diagnostics, never a replay or wired source."""
        with self.state_lock:
            state = self.state
            wifi = self.options.get("wifi", {}).get("ip")
            robot = self.options.get("rtc", {}).get("robot")
            if (not wifi or not robot or state.get("source") != "bridge" or state["status"] not in ("live", "waiting")
                    or state.get("ip") != wifi or not state.get("wireless_relay")
                    or not {robot, INTERNAL}.intersection(state.get("upstream", []))):
                return {}
            topic = "rt/lf/lowstate"
            row = next((r for r in state["rows"] if r["topic"] == topic), None)
            if not row or not row["selected"] or not row["fresh"] or row.get("issues"):
                return {}
            elapsed = time.perf_counter() - state["updated"]
            if not 0 <= elapsed <= .8:
                return {}
            sample = row["sample"]
            imu = sample.get("imu_state", {})
            return dict(robot=robot, frames=row["frames"], tick=sample.get("tick"),
                        age_ms=row["age_ms"] + round(elapsed * 1000),
                        imu={k: imu.get(k) for k in ("quaternion", "rpy")},
                        angles=[m.get("q") for m in sample.get("motor_state", [])[:12]])

    def start(self, source, body_only=False):
        if source not in self.options:
            raise ValueError("未配置此来源")
        if self.thread and self.thread.is_alive():
            raise ValueError("请先断开当前采集")
        opts = self.options[source]
        managed = opts.get("managed", [])
        if type(body_only) is not bool or (body_only and (
                source != "bridge" or not managed or "--topics" in managed or "--wired" in managed)):
            raise ValueError("当前来源不支持仅机身状态")
        self.end.clear()
        self.selected = (
            set(RTC) - {VIDEO_KEY}
            if source == "rtc"
            else (set(BRIDGE) & NORMAL if source in ("bridge", "onboard") else set(NORMAL))
        )
        if "--topics" in managed:
            self.selected = set(managed[managed.index("--topics") + 1:])
        if body_only:
            self.selected = set(BODY_TOPICS)
            opts = dict(opts, managed=[*managed, "--topics", *sorted(BODY_TOPICS)], body_only=True)
        self.set_idle()
        with self.state_lock:
            self.state.update(source=source, status="connecting", body_only=body_only)
        self.thread = threading.Thread(target=self._run, args=(source, opts), daemon=True)
        self.thread.start()

    def stop(self):
        self.end.set()
        self.set_idle()
        if self.thread:
            self.thread.join(timeout=5)
        self.recorder.stop()

    def action(self, cmd, data):
        with self.control:
            if cmd == "start":
                self.start(data.get("source"), data.get("body_only", False))
            elif cmd == "stop":
                self.stop()
            elif cmd == "select":
                t = data.get("topic")
                with self.state_lock:
                    if not any(row["topic"] == t and row["supported"] for row in self.state["rows"]):
                        raise ValueError("仅可订阅所列传感器")
                    if type(data.get("enabled")) is not bool:
                        raise ValueError("订阅参数无效")
                    if data["enabled"]:
                        self.selected.add(t)
                    else:
                        self.selected.discard(t)
                        if t == VIDEO_KEY:
                            self.picture = None
                        if self.cloud and self.cloud[0] == t:
                            self.cloud = None
            elif cmd == "record":
                available = {
                    r["topic"]
                    for r in self.snapshot()["rows"]
                    if r.get("recordable") and r["selected"] and r["fresh"]
                }
                topics = data.get("topics", sorted(available))
                if not isinstance(topics, list) or not set(topics) <= available:
                    raise ValueError("请先订阅有数据的标准 ROS 2 话题")
                self.recorder.start(topics)
            elif cmd == "finish":
                self.recorder.stop()
            else:
                raise ValueError("未知操作")
        return self.snapshot()

    def _launch_bridge(self, args):
        CACHE.mkdir(parents=True, exist_ok=True)
        with (CACHE / "managed-bridge.log").open("ab") as log:
            command = [sys.executable, "-X", "utf8", "-u", str(root / "script/as2-relay.py")]
            return launch([*command, "--supervised", *args], stdout=log, stderr=log)

    def _run(self, source, opts):
        adapter = None
        child = None
        checks = {}
        session_start = time.time()
        error = ""
        try:
            dds = source in ("wired", "wifi")
            if dds:
                peers = load_peers(opts.get("trace")) + opts.get("peers", [])
                adapter = Capture(opts["ip"], opts["mode"], peers, self.selected, opts.get("domain", 0))
            elif source == "rtc":
                adapter = RTCSource(opts["robot"])
            else:
                if source == "onboard":
                    child, endpoint = onboard_tunnel(opts["ip"], self.end)
                    opts = dict(opts, endpoint=endpoint)
                    checks["机载 SSH"] = ""
                elif opts.get("managed"):
                    checks = bridge_checks(opts["managed"], self.options)
                    failures = [name for name, reason in checks.items() if reason]
                    if failures:
                        raise RuntimeError("请打开连接详情检查" + "、".join(failures))
                    if self.end.is_set():
                        return
                    child = self._launch_bridge(opts["managed"])
                    if self.end.wait(2.5):
                        return
                adapter = BridgeSource(opts["endpoint"], opts["namespace"], opts["kind"])
            adapter.on_cdr = self.recorder.push
            nic = interface_for(opts["ip"]) if dds or source == "onboard" else ""
            last = 0
            previous = set()
            began = time.perf_counter()
            last_sys = 0
            relay = {}
            proc = psutil.Process()
            cpu = proc.cpu_percent()
            net = None
            net_last = None
            while not self.end.is_set():
                if child and child.poll() is not None:
                    if source == "onboard":
                        raise RuntimeError("机载 SSH 已断开，请检查有线连接后重连")
                    raise RuntimeError("本机桥接进程已退出，请查看 .cache/sensors/managed-bridge.log")
                with self.state_lock:
                    wanted = set(self.selected)
                for t in previous - wanted:
                    adapter.metrics.pop(t, None)
                    adapter.clouds.pop(t, None)
                previous = wanted
                adapter.update(wanted)
                now = time.perf_counter()
                if now - last < 0.2:
                    continue
                last = now
                if now - last_sys >= 1:
                    cpu = proc.cpu_percent()
                    relay = relay_report(opts) if source == "bridge" else {}
                    counter = psutil.net_io_counters(pernic=True).get(relay.get("interface", nic))
                    net = None
                    if counter and net_last is not None:
                        net = round(max(0, counter.bytes_recv - net_last) * 8e-6 / (now - last_sys), 3)
                    net_last = counter.bytes_recv if counter else None
                    last_sys = now
                if source == "rtc" and adapter.local and not nic:
                    nic = interface_for(adapter.local)
                rows, cloud, picture = topic_rows(
                    adapter, wanted, opts.get("body_only"), relay, now)
                streams = stream_health(rows, wanted, opts.get("body_only")) if source != "rtc" else {}
                ready = not any(streams.values()) if streams else any(r["fresh"] for r in rows)
                missing = [name for name, error in streams.items() if error]
                if "--robot" in opts.get("managed", []):
                    discovered = (relay.get("time", 0) >= session_start
                                  and any(relay.get("publishers", {}).values()))
                    checks["无线 DDS 发现"] = "" if discovered else (
                        "等待设备回应" if now - began < 12 else "请核对机器狗 Wi-Fi 地址，重启后可能需要刷新发现记录")
                if source == "onboard":
                    checks["机载 Zenoh"] = "" if adapter.ready else "等待机载服务 7447"
                    if not adapter.ready and now - began > 10:
                        raise RuntimeError("SSH 已连接，但未收到机载 Zenoh 响应，请检查机载桥接服务")
                with self.state_lock:
                    if self.end.is_set():
                        break
                    self.cloud = cloud
                    self.picture = picture
                    self.state = dict(
                        source=source,
                        body_only=opts.get("body_only", False),
                        rows=rows,
                        wireless_relay=bool(child and relay.get("time", 0) >= session_start
                                            and "--wired" not in opts.get("managed", [])),
                        interface=relay.get("interface", nic),
                        ip=relay.get("ip", opts.get("ip", getattr(adapter, "local", ""))),
                        endpoint=opts.get("endpoint"),
                        upstream=sorted(
                            {
                                v.split(":")[0]
                                for pubs in relay.get("publishers", {}).values()
                                for p in pubs
                                for v in p["locators"]
                            }
                        ),
                        uptime=round(now - began),
                        cpu=cpu,
                        memory=round(proc.memory_info().rss / 1048576, 1),
                        host_ram=psutil.virtual_memory().percent,
                        net=net,
                        overflow=getattr(adapter, "overflow", 0),
                        reconnects=getattr(adapter, "reconnects", None),
                        checks={**checks, **streams},
                        status=("live" if ready else "waiting") if adapter.ready else "connecting",
                        domain=opts.get("domain", 0) if dds else None,
                        updated=now,
                        error=("等待" + "、".join(missing) + "，请查看连接详情"
                               if adapter.ready and missing and now - began > 5 else ""),
                    )
        except Exception as exc:
            error = str(exc)[:160] if isinstance(exc, (RuntimeError, ValueError)) else type(exc).__name__
        finally:
            with ExitStack() as cleanup:
                if adapter and hasattr(adapter, "close"):
                    cleanup.callback(adapter.close)
                cleanup.callback(self.recorder.stop)
                if child:
                    cleanup.callback(stop_worker, child, timeout=1 if source == "onboard" else 5)
                if self.end.is_set():
                    error = ""
                self.set_idle(error, checks if error and source == "bridge" else None)
            del adapter
            gc.collect()
