"""Local control plane for read-only capture. One transport per session."""

from contextlib import ExitStack
import gc
import psutil
import threading
import time
from .schema import CLOUD
from .collector import Capture, NORMAL, load_peers, LASER_IMU
from .adapters import RTC, VIDEO_KEY, BrowserPreview, RECORDABLE
from .record import Recorder
from .transport import interface_for
from .wireless import WirelessDiscovery

STREAM_NAMES = {
    CLOUD: "雷达点云", LASER_IMU: "雷达 IMU",
}


def stream_health(rows, wanted):
    """Only the selected task inputs gate readiness. Keep partial previews visible."""
    required = wanted & {CLOUD, LASER_IMU}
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


def topic_rows(adapter, wanted, now):
    """Build one consistent preview from discovery and the latest selected samples."""
    rows = []
    cloud = None
    pauses = getattr(adapter, "pauses", None)
    for t, endpoints, meta in sorted(adapter.topics()):
        supported = meta["supported"]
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
    return rows, cloud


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
            self.preview = None

    def snapshot(self):
        with self.state_lock:
            result = dict(self.state)
        if result.get("updated") and time.perf_counter() - result["updated"] > 2:
            result.update(rows=[], status="offline", checks={}, error="采集端无响应")
        settings = {
            k: {
                a: b
                for a, b in opts.items()
                if a in ("ip", "robot", "domain")
            }
            for k, opts in self.options.items()
        }
        return dict(result, sources=list(self.options), settings=settings, record=self.recorder.status())

    def start(self, source, owner=None):
        if source not in self.options:
            raise ValueError("未配置此来源")
        if self.thread and self.thread.is_alive():
            raise ValueError("请先断开当前采集")
        opts = self.options[source]
        self.end.clear()
        self.selected = RTC - {VIDEO_KEY} if source == "rtc" else set(NORMAL)
        self.set_idle()
        with self.state_lock:
            self.state.update(source=source, status="connecting")
            if source == "rtc":
                self.preview = BrowserPreview(opts["robot"], owner=owner)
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
                self.start(data.get("source"), data.get("owner"))
            elif cmd == "rtc":
                with self.state_lock:
                    if not self.preview:
                        raise ValueError("浏览器预览已结束")
                    self.preview.receive(data.get("owner"), data.get("frames"))
                    self.preview.origin = data.get("robot") or self.preview.origin
                    self.preview.local = data.get("local") or ""
            elif cmd == "stop":
                preview = self.preview
                if "owner" in data and (not preview or preview.owner != data["owner"]):
                    raise ValueError("采集会话已变更")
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

    def _run(self, source, opts):
        adapter = discovery = None
        error = ""
        try:
            dds = source in ("wired", "wifi")
            if dds:
                peers = load_peers(opts.get("trace")) + opts.get("peers", [])
                robot = None
                if source == "wifi" and not opts.get("peers"):
                    robot = self.options.get("rtc", {}).get("robot")
                    if robot:
                        if not peers:
                            raise ValueError("缺少 DDS 发现记录，请先运行 -RefreshPeers")
                        discovery = WirelessDiscovery(opts["ip"], robot, peers)
                        peers = [discovery.peer]
                adapter = Capture(opts["ip"], opts["mode"], peers, self.selected,
                                  opts.get("domain", 0), wireless_robot=robot)
            elif source == "rtc":
                adapter = self.preview
            else:
                raise ValueError("未知采集来源")
            adapter.on_cdr = self.recorder.push
            nic = interface_for(opts["ip"]) if dds else ""
            local = ""
            last = 0
            previous = set()
            began = time.perf_counter()
            last_sys = 0
            proc = psutil.Process()
            cpu = proc.cpu_percent()
            net = None
            net_last = None
            while not self.end.is_set():
                with self.state_lock:
                    wanted = set(self.selected)
                for t in previous - wanted:
                    adapter.metrics.pop(t, None)
                    adapter.clouds.pop(t, None)
                previous = wanted
                if discovery:
                    discovery.step()
                adapter.update(wanted)
                now = time.perf_counter()
                if now - last < 0.2:
                    continue
                last = now
                if now - last_sys >= 1:
                    cpu = proc.cpu_percent()
                    counter = psutil.net_io_counters(pernic=True).get(nic)
                    net = None
                    if counter and net_last is not None:
                        net = round(max(0, counter.bytes_recv - net_last) * 8e-6 / (now - last_sys), 3)
                    net_last = counter.bytes_recv if counter else None
                    last_sys = now
                if not dds and adapter.local != local:
                    local = adapter.local
                    net_last = net = None
                    try:
                        nic = interface_for(local) if local else ""
                    except RuntimeError:
                        nic = ""
                rows, cloud = topic_rows(adapter, wanted, now)
                streams = stream_health(rows, wanted) if dds else {}
                ready = not any(streams.values()) if streams else any(r["fresh"] for r in rows)
                missing = [name for name, error in streams.items() if error]
                with self.state_lock:
                    if self.end.is_set():
                        break
                    self.cloud = cloud
                    self.state = dict(
                        source=source,
                        browserPending=source == "rtc" and not adapter.owner,
                        rows=rows,
                        interface=nic,
                        ip=opts.get("ip", getattr(adapter, "local", "")),
                        uptime=round(now - began),
                        cpu=cpu,
                        memory=round(proc.memory_info().rss / 1048576, 1),
                        host_ram=psutil.virtual_memory().percent,
                        net=net,
                        overflow=getattr(adapter, "overflow", 0),
                        checks=streams,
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
                if discovery:
                    cleanup.callback(discovery.sock.close)
                if adapter and hasattr(adapter, "close"):
                    cleanup.callback(adapter.close)
                cleanup.callback(self.recorder.stop)
                if self.end.is_set():
                    error = ""
                self.set_idle(error)
            del adapter
            gc.collect()
