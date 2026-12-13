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
from worker_io import launch, stop_worker
from .schema import CLOUD, root
from .collector import Capture, NORMAL, load_peers, CACHE, INTERNAL
from .adapters import RTC, BRIDGE, VIDEO_KEY, RTCSource, BridgeSource, RECORDABLE
from .record import Recorder
from .transport import interface_for

BODY_TOPICS = {"rt/lf/lowstate", "rt/lf/sportmodestate"}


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

    def set_idle(self, error=""):
        with self.state_lock:
            self.state = {"source": "", "rows": [], "status": "offline", "error": error}
            self.cloud = None
            self.picture = None

    def snapshot(self):
        with self.state_lock:
            result = dict(self.state)
        if result.get("updated") and time.perf_counter() - result["updated"] > 2:
            result.update(rows=[], status="offline", error="采集端无响应")
        settings = {
            k: {
                a: b
                for a, b in opts.items()
                if a in ("ip", "robot", "endpoint", "namespace", "domain", "kind")
            }
            for k, opts in self.options.items()
        }
        managed = self.options.get("bridge", {}).get("managed", [])
        return dict(result, sources=list(self.options), settings=settings, record=self.recorder.status(),
                    body_option=bool(managed and "--topics" not in managed and "--wired" not in managed))

    def bridge_lowstate(self):
        """Expose only the latest wireless bridge diagnostics, never a replay or wired source."""
        with self.state_lock:
            state = self.state
            wifi = self.options.get("wifi", {}).get("ip")
            robot = self.options.get("rtc", {}).get("robot")
            if (not wifi or not robot or state.get("source") != "bridge" or state["status"] != "live"
                    or state.get("ip") != wifi or not state.get("wireless_relay")
                    or INTERNAL not in state.get("upstream", [])):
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
            else (set(BRIDGE) & NORMAL if source == "bridge" else set(NORMAL))
        )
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
                    if r.get("recordable") and r["selected"] and r["frames"]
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
        if "--wired" not in args and "rtc" in self.options and "wifi" in self.options:
            check_wifi_route(self.options["wifi"]["ip"], self.options["rtc"]["robot"])
        with socket.socket() as sock:
            if sock.connect_ex(("127.0.0.1", 7447)) == 0:
                raise RuntimeError("本机 7447 已有服务，请使用外部桥接模式")
        with (CACHE / "managed-bridge.log").open("ab") as log:
            command = [sys.executable, "-X", "utf8", "-u", str(root / "script/as2-relay.py")]
            return launch([*command, "--supervised", *args], stdout=log, stderr=log)

    def _run(self, source, opts):
        adapter = None
        child = None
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
                if opts.get("managed"):
                    child = self._launch_bridge(opts["managed"])
                    if self.end.wait(2.5):
                        return
                adapter = BridgeSource(opts["endpoint"], opts["namespace"], opts["kind"])
            adapter.on_cdr = self.recorder.push
            nic = interface_for(opts["ip"]) if dds else ""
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
                fresh = any(r["fresh"] for r in rows)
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
                        status=("live" if fresh else "waiting") if adapter.ready else "connecting",
                        domain=opts.get("domain", 0) if dds else None,
                        updated=now,
                        error=("未收到机身数据，请核对无线链路和 DDS 发布端口缓存。"
                               if child and not fresh and now - began > 10 else ""),
                    )
        except Exception as exc:
            error = str(exc)[:160] if isinstance(exc, (RuntimeError, ValueError)) else type(exc).__name__
        finally:
            with ExitStack() as cleanup:
                if adapter and hasattr(adapter, "close"):
                    cleanup.callback(adapter.close)
                cleanup.callback(self.recorder.stop)
                if child:
                    cleanup.callback(stop_worker, child, timeout=5)
                self.set_idle(error)
            del adapter
            gc.collect()
