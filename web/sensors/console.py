"""Local control plane for read-only capture. One transport per session."""

from collections import deque
from datetime import datetime, timezone
import gc
import logging
from ipaddress import IPv4Address
import json
import psutil
import subprocess
import sys
import socket
import threading
import time
from .schema import CLOUD, ROBOT, name, root
from .collector import Capture, LASER_IMU, NORMAL, load_peers, CACHE, INTERNAL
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


class Center:
    def __init__(self, options):
        self.options = options
        self.control = threading.Lock()
        self.state_lock = threading.Lock()
        self.thread = None
        self.end = threading.Event()
        self.recorder = Recorder()
        self.mapping = None
        self.onboard = False
        self.incident = None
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
        return dict(result, mapping=self.mapping, incident=self.incident, onboard=self.onboard, sources=list(self.options), settings=settings, record=self.recorder.status(),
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

    def reserve_onboard(self):
        with self.control:
            if self.state.get("source") or self.mapping or self.onboard:
                raise ValueError("请先断开电脑采集，避免重复订阅")
            self.onboard = True

    def release_onboard(self):
        with self.control:
            self.onboard = False

    def begin_mapping(self, source):
        """Borrow existing resources, release only what this job started."""
        with self.control:
            if self.mapping:
                raise ValueError("已有建图任务")
            required = {CLOUD, LASER_IMU}
            active = self.state.get("source")
            if (active or source) not in ("bridge", "wifi", "wired") or self.state.get("body_only"):
                raise ValueError("请先断开仅机身或视频连接，再选择雷达来源")
            rec = self.recorder.detail
            borrowed = rec["recording"]
            if borrowed and not required.issubset(rec["topics"]):
                raise ValueError("当前录制缺少点云或雷达 IMU，请先结束录制")
            managed = self.options.get(active or source, {}).get("managed", [])
            if "--topics" in managed and not required.issubset(managed):
                raise ValueError("当前桥接配置缺少点云或雷达 IMU")
            if not active:
                self.start(source)
            with self.state_lock:
                self.map_added = required - self.selected
                self.selected.update(required)
            try:
                if not borrowed:
                    self.recorder.start(sorted(required))
            except Exception:
                self._restore_mapping(not active)
                raise
            self.mapping = dict(connection=not active, recording=not borrowed,
                                dataset=self.recorder.detail["dataset"])
            return self.mapping.copy()

    def _restore_mapping(self, disconnect):
        if disconnect:
            self.stop()
        else:
            with self.state_lock:
                self.selected.difference_update(self.map_added)

    def end_mapping(self):
        with self.control:
            task = self.mapping
            if not task:
                return {}
            try:
                if task["recording"]:
                    self.recorder.stop()
                self._restore_mapping(task["connection"])
                rec = self.recorder.detail
                return dict(written=rec.get("written"), dropped=rec.get("dropped"), error=rec.get("error"),
                            clouds=rec.get("counts", {}).get(CLOUD, 0),
                            imu=rec.get("counts", {}).get(LASER_IMU, 0))
            finally:
                self.mapping = None

    def action(self, cmd, data):
        with self.control:
            if self.onboard and cmd == "start":
                raise ValueError("机载录制期间请勿重复采集")
            if self.mapping:
                if cmd in ("stop", "start", "record", "finish"):
                    raise ValueError("建图正在使用采集和录制，请先结束建图")
                if cmd == "select" and (self.mapping["connection"] or data.get("topic") in (CLOUD, LASER_IMU)):
                    raise ValueError("建图期间保留当前任务订阅")
            if (cmd == "select" and data.get("enabled") is False
                    and self.recorder.detail["recording"] and data.get("topic") in self.recorder.topics):
                raise ValueError("录制期间不能取消该话题")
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

    def _save_incident(self, history, reason):
        if not history:
            return
        from resource_store import roots
        try:
            folder = roots()[0] / "diagnostics"
            folder.mkdir(exist_ok=True, parents=True)
            key = datetime.now(timezone.utc).strftime("incident-%Y%m%dT%H%M%S-%fZ.json")
            path = folder / key
            path.write_text(json.dumps(dict(reason=reason, samples=list(history)), ensure_ascii=False),
                            encoding="utf8")
            self.incident = str(path)
        except OSError:
            logging.warning("未能保存采集异常回溯", exc_info=True)

    def _run(self, source, opts):
        history = deque(maxlen=151)
        last_fresh = None
        incident_saved = False
        adapter = None
        child = None
        session_start = time.time()
        error = ""
        try:
            dds = source in ("wired", "wifi")
            if dds:
                allowed = ROBOT
                peers = load_peers(opts.get("trace")) + opts.get("peers", [])
                adapter = Capture(opts["ip"], opts["mode"], peers, self.selected, opts.get("domain", 0))
            elif source == "rtc":
                allowed = RTC
                adapter = RTCSource(opts["robot"])
            else:
                allowed = BRIDGE
                if opts.get("managed"):
                    if "--wired" not in opts["managed"] and "rtc" in self.options and "wifi" in self.options:
                        check_wifi_route(self.options["wifi"]["ip"], self.options["rtc"]["robot"])
                    with socket.socket() as sock:
                        if sock.connect_ex(("127.0.0.1", 7447)) == 0:
                            raise RuntimeError("本机 7447 已有服务，请使用外部桥接模式")
                    with (CACHE / "managed-bridge.log").open("ab") as log:
                        child = subprocess.Popen(
                            [
                                sys.executable,
                                "-X",
                                "utf8",
                                "-u",
                                str(root / "script/as2-relay.py"),
                                "--supervised",
                                *opts["managed"],
                            ],
                            stdin=subprocess.PIPE,
                            stdout=log,
                            stderr=log,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                        )
                    self.end.wait(2.5)
                    if self.end.is_set():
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
                if child and (CLOUD in previous) != (CLOUD in wanted):
                    child.stdin.write(b"1" if CLOUD in wanted else b"0")
                    child.stdin.flush()
                for t in previous - wanted:
                    adapter.metrics.pop(t, None)
                    adapter.clouds.pop(t, None)
                previous = wanted
                if dds:
                    adapter.selected = wanted
                    adapter.step()
                else:
                    adapter.update(wanted)
                now = time.perf_counter()
                if now - last < 0.2:
                    continue
                last = now
                if now - last_sys >= 1:
                    cpu = proc.cpu_percent()
                    relay = {}
                    if (
                        source == "bridge"
                        and opts["endpoint"] == "tcp/127.0.0.1:7447"
                        and opts["namespace"] == "as2"
                    ):
                        try:
                            candidate = json.loads((CACHE / "relay.json").read_text(encoding="utf8"))
                            if (
                                abs(time.time() - candidate["time"]) < 3
                                and candidate["kind"] == opts["kind"]
                            ):
                                relay = candidate
                        except (OSError, ValueError, KeyError):
                            pass
                    counter = psutil.net_io_counters(pernic=True).get(relay.get("interface", nic))
                    net = None
                    if counter and net_last is not None:
                        net = round(max(0, counter.bytes_recv - net_last) * 8e-6 / (now - last_sys), 3)
                    net_last = counter.bytes_recv if counter else None
                    last_sys = now
                if source == "rtc" and adapter.local and not nic:
                    nic = interface_for(adapter.local)
                rows = []
                cloud = None
                picture = None
                if dds:
                    topics = adapter.observed
                    sources = adapter.dds.active
                    ready = True
                else:
                    topics = allowed
                    sources = allowed
                    ready = adapter.ready
                for t in sorted(topics):
                    active = t in sources
                    endpoints = topics[t] if dds else relay.get("publishers", {}).get(t, [])
                    supported = t in allowed and (not opts.get("body_only") or t in BODY_TOPICS) and (
                        not dds or any(x["type"] == name(allowed[t]) for x in endpoints)
                    )
                    selected = t in wanted and supported
                    row = dict(
                        topic=t,
                        selected=selected,
                        supported=supported,
                        present=active,
                        recordable=t in RECORDABLE and source != "rtc",
                        visible=active if dds else (bool(endpoints) if relay else None),
                        key=adapter.key(t) if source == "bridge" else t,
                        type=endpoints[0]["type"]
                        if dds
                        else (
                            "H264 / JPEG"
                            if t == VIDEO_KEY
                            else ("WebRTC JSON" if source == "rtc" else name(allowed[t]))
                        ),
                        publishers=sorted(set(x["process"] for x in endpoints)),
                        origin=sorted(set(e for x in endpoints for e in x["locators"]))
                        if dds
                        else [adapter.origin],
                        qos=[x["qos"] for x in endpoints],
                        frames=0,
                        hz=0,
                        mbps=0,
                        fresh=False,
                        error=adapter.dds.errors.get(t, "") if dds else "",
                    )
                    if selected and t in adapter.metrics:
                        row.update(adapter.metrics[t].report(now, active and ready))
                        if row["fresh"] and t in adapter.clouds and (not cloud or t == CLOUD):
                            cloud = (t, *adapter.clouds[t])
                        if t == CLOUD and dds:
                            row["preview_pauses"] = adapter.pauses
                        if t == CLOUD and relay:
                            row["preview_pauses"] = relay["cloud_pauses"]
                        if row["fresh"] and t == VIDEO_KEY:
                            picture = adapter.picture
                    rows.append(row)
                fresh = any(r["fresh"] for r in rows)
                # A bounded diagnostic trace contains only rates and timing, never controller payloads.
                history.append(dict(at=time.time(), source=source, dropped=self.recorder.detail.get("dropped",0),
                                    streams={r["topic"]:{k:r.get(k) for k in
                                             ("hz","frames","mbps","fresh","relative_lag_ms","preview_pauses")}
                                             for r in rows if r["selected"]}))
                while history and history[0]["at"] < history[-1]["at"] - 30:
                    history.popleft()
                if fresh or not wanted:
                    last_fresh = now if fresh else None
                elif last_fresh and now - last_fresh >= 4 and not incident_saved:
                    self._save_incident(history, "所有已选数据流停更")
                    incident_saved = True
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
                        status=("live" if fresh else "waiting") if ready else "connecting",
                        domain=opts.get("domain", 0) if dds else None,
                        updated=now,
                        error=("未收到机身数据，请核对无线链路和 DDS 发布端口缓存。"
                               if child and not fresh and now - began > 10 else ""),
                    )
        except Exception as exc:
            error = str(exc)[:160] if isinstance(exc, (RuntimeError, ValueError)) else type(exc).__name__
        finally:
            if error and not self.end.is_set() and not incident_saved:
                self._save_incident(history, error)
            self.set_idle(error)
            if child:
                child.stdin.close()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.terminate()
            self.recorder.stop()
            if adapter and hasattr(adapter, "close"):
                adapter.close()
            del adapter
            gc.collect()
