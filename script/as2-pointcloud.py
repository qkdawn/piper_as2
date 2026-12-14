#!/usr/bin/env python3
"""Serve the AS2 test dashboard and receive live PointCloud2 frames over DDS."""

import argparse
from dataclasses import dataclass
from pathlib import Path
import socket
import sys
from threading import Event, Thread
from time import monotonic, sleep
from urllib.parse import quote
from xml.sax.saxutils import quoteattr


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
from local_http import LoopbackHandler, LocalServer, loopback
from as2_camera import CAMERA_FRAME, CAMERA_PORT
from as2_control import ACTIONS, JOGS
from as2_page import (
    ASSETS, CAMERA_PAGE, HTML, JAVASCRIPT, PAGE, PAGE_HEADERS, POINTCLOUD_PAGE,
    POINTCLOUD_VIEWER, render_page,
)


DEFAULT_TOPIC = "rt/utlidar/cloud_livox_mid360"
DEFAULT_PEERS = (
    "192.168.123.161", "192.168.123.18",
    "192.168.123.161:7400", "192.168.123.18:7400",
)
STALE_SECONDS = 2
WEB = Path(__file__).with_name("pointcloud")
CONTROL_PORT = 8766
CONTROL_POST_ROUTES = {
    *(f"/api/command/{name}" for name in (*ACTIONS, "stop")),
    *(f"/api/jog/{name}" for name in (*JOGS, "stop")),
    "/api/posture/stand-up", "/api/posture/stand-down",
}


from sensors.cloud import cloud_xyz


def dds_config(interface, peers):
    peer_xml = "".join(f"<Peer address={quoteattr(peer)}/>" for peer in peers)
    # A real scan is over 1 MiB before DDS splits it into UDP fragments.
    return f"""<CycloneDDS><Domain>
        <General><Interfaces><NetworkInterface name={quoteattr(interface)} multicast="true"/></Interfaces>
        <AllowMulticast>true</AllowMulticast></General>
        <Discovery><Peers>{peer_xml}</Peers>
        <ParticipantIndex>none</ParticipantIndex><SPDPInterval>1s</SPDPInterval></Discovery>
        <Internal><SocketReceiveBufferSize min="4MB"/></Internal>
        </Domain></CycloneDDS>"""


def list_topics(participant, duration):
    from cyclonedds.builtin import BuiltinDataReader, BuiltinTopicDcpsPublication
    from cyclonedds.internal import InvalidSample

    reader = BuiltinDataReader(participant, BuiltinTopicDcpsPublication)
    seen = set()
    deadline = monotonic() + duration
    while monotonic() < deadline:
        for sample in reader.take(64):
            if isinstance(sample, InvalidSample):
                continue
            publication = (sample.topic_name, sample.type_name)
            if publication not in seen:
                seen.add(publication)
                print(*publication, sep="\t", flush=True)
        sleep(0.05)

    if not any("PointCloud2" in type_name for _, type_name in seen):
        print("在本次发现窗口内未发现 PointCloud2 发布者。", file=sys.stderr)


@dataclass(frozen=True)
class Frame:
    sequence: int
    received_at: float
    coordinate_frame: str
    payload: bytes


class CloudServer(LocalServer):
    def __init__(self, port, topic):
        super().__init__(port, CloudHandler)
        self.topic = topic
        self.control_port = CONTROL_PORT
        self.camera_port = CAMERA_PORT
        self.latest = None
        self.stopping = Event()


class CloudHandler(LoopbackHandler):
    protocol_version = "HTTP/1.1"

    timeout = 5
    files = ASSETS | {
        POINTCLOUD_VIEWER: (WEB / "index.html", HTML),
        "/viewer.js": (WEB / "viewer.js", JAVASCRIPT),
    }

    def get(self, path):
        try:
            if path in {"/", PAGE, POINTCLOUD_PAGE, CAMERA_PAGE}:
                self.reply(200, render_page(path, dashboard=True), HTML, PAGE_HEADERS)
            elif path == "/cloud":
                self.send_cloud()
            elif path in {"/api/status", CAMERA_FRAME}:
                self.forward_api(path)
            elif path == "/favicon.ico":
                self.reply(204)
            else:
                self.reply(404)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass

    def do_POST(self):
        self.close_connection = True
        if not self.same_origin():
            return self.json(403, {"error": "控制请求必须来自机械狗页面"})
        if self.path not in CONTROL_POST_ROUTES:
            return self.json(404, {"error": "未知动作指令"})
        try:
            body = self.read_body(256)
        except (TimeoutError, ValueError):
            return self.json(400, {"error": "无效的控制请求长度"})
        self.forward_api(self.path, body)

    def forward_api(self, path, body=None):
        camera = path == CAMERA_FRAME
        port = self.server.camera_port if camera else self.server.control_port
        service = "机械狗相机服务" if camera else "机械狗控制服务"
        response_headers = {"Cross-Origin-Resource-Policy": "same-origin"} if camera else None
        try:
            status, headers, result = loopback(port, path, body, timeout=3 if camera else 11,
                                                content_type=self.headers.get("Content-Type"))
        except TimeoutError:
            return self.json(504, {"error": f"{service}未及时返回"}, response_headers)
        except OSError:
            return self.json(502, {"error": f"无法连接{service}"}, response_headers)
        self.reply(status, result, headers.get("Content-Type"), response_headers)

    def send_cloud(self):
        frame = self.server.latest
        topic = quote(self.server.topic)
        if frame is None or monotonic() - frame.received_at >= STALE_SECONDS:
            return self.reply(204, headers={"X-Cloud-Topic": topic, "X-Cloud-State": "waiting" if frame is None else "stale"})
        self.cloud(frame.payload, topic, quote(frame.coordinate_frame), frame.sequence, f'"{frame.sequence}"')


def receive_clouds(reader, server, max_points):
    from cyclonedds.internal import InvalidSample

    sequence = 0
    last_error = None
    while not server.stopping.is_set():
        for message in reader.take(1):
            if isinstance(message, InvalidSample):
                continue
            try:
                xyz = cloud_xyz(message, max_points)
            except ValueError as error:
                if str(error) != last_error:
                    last_error = str(error)
                    print(last_error, file=sys.stderr, flush=True)
                continue

            last_error = None
            sequence += 1
            server.latest = Frame(sequence, monotonic(), message.header.frame_id, xyz.tobytes())
            if sequence == 1:
                print(f"收到首帧 · {message.header.frame_id} · {len(xyz):,} 点", flush=True)

        server.stopping.wait(0.02)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interface", default="en8", help="连接机械狗的有线网口")
    parser.add_argument("--peer", action="append", help="DDS 发现地址，可附加 UDP 端口并重复指定")
    parser.add_argument("--domain", type=int, default=0, help="DDS 域 ID")
    parser.add_argument("--topic", default=DEFAULT_TOPIC, help="完整 DDS 点云话题，包含 rt/ 前缀")
    parser.add_argument("--port", type=int, default=8765, help="本地网页端口")
    parser.add_argument("--max-points", type=int, default=120_000, help="网页每帧的最大点数")
    parser.add_argument("--list-topics", action="store_true", help="只读扫描 DDS 发布话题 8 秒")
    args = parser.parse_args()
    if args.interface not in {name for _, name in socket.if_nameindex()}:
        parser.error(f"当前没有网口 {args.interface!r}，请用 --interface 指定实际有线网口")
    if not 0 <= args.domain <= 232 or not 1 <= args.port <= 65535 or args.max_points < 1:
        parser.error("domain 应为 0–232，port 应为 1–65535，max-points 应为正整数")

    from cyclonedds.core import DDSException
    from cyclonedds.domain import Domain, DomainParticipant
    from cyclonedds.qos import Policy, Qos
    from cyclonedds.sub import DataReader
    from cyclonedds.topic import Topic
    from unitree_sdk2py.idl.sensor_msgs.msg.dds_ import PointCloud2_

    try:
        peers = args.peer or DEFAULT_PEERS
        domain = Domain(args.domain, dds_config(args.interface, peers))
        participant = DomainParticipant(args.domain)
        if args.list_topics:
            list_topics(participant, duration=8)
            return

        topic = Topic(participant, args.topic, PointCloud2_)
        qos = Qos(Policy.Reliability.Reliable(max_blocking_time=100_000_000), Policy.History.KeepLast(1))
        reader = DataReader(participant, topic, qos)
        with CloudServer(args.port, args.topic) as server:
            worker = Thread(target=receive_clouds, args=(reader, server, args.max_points))
            worker.start()
            print(f"打开 http://127.0.0.1:{server.server_port}", flush=True)
            print(f"在 {args.interface} 等待 {args.topic}，DDS domain {args.domain}", flush=True)
            try:
                server.serve_forever()
            finally:
                server.stopping.set()
                worker.join()

        # Keep the configured DDS domain alive until all readers have stopped.
        del reader, topic, participant, domain
    except KeyboardInterrupt:
        pass
    except (DDSException, OSError) as error:
        parser.exit(1, f"启动失败 · {error}\n")


if __name__ == "__main__":
    main()
