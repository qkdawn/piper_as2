"""Local control plane for read-only capture. One transport per session."""

import gc
import json
import psutil
import subprocess
import sys
import socket
import threading
import time
from .schema import CLOUD, ROBOT, name, root
from .collector import Capture, NORMAL, load_peers, CACHE
from .adapters import RTC, BRIDGE, VIDEO_KEY, RTCSource, BridgeSource, RECORDABLE
from .record import Recorder
from .transport import interface_for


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
        return dict(result, sources=list(self.options), settings=settings, record=self.recorder.status())

    def start(self, source):
        if source not in self.options:
            raise ValueError("未配置此来源")
        if self.thread and self.thread.is_alive():
            raise ValueError("请先断开当前采集")
        self.end.clear()
        self.selected = (
            set(RTC) - {VIDEO_KEY}
            if source == "rtc"
            else (set(BRIDGE) & NORMAL if source == "bridge" else set(NORMAL))
        )
        self.set_idle()
        with self.state_lock:
            self.state.update(source=source, status="connecting")
        self.thread = threading.Thread(target=self._run, args=(source, self.options[source]), daemon=True)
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
                self.start(data.get("source"))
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

    def _run(self, source, opts):
        adapter = None
        child = None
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
                    supported = t in allowed and (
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
                with self.state_lock:
                    if self.end.is_set():
                        break
                    self.cloud = cloud
                    self.picture = picture
                    self.state = dict(
                        source=source,
                        rows=rows,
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
                        error="",
                    )
        except Exception as exc:
            error = str(exc)[:160] if isinstance(exc, (RuntimeError, ValueError)) else type(exc).__name__
        finally:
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
