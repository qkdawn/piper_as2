"""Loopback-only, read-only AS2 WebRTC dashboard (separate from DDS/control)."""

import argparse
import base64
from http.client import HTTPConnection, HTTPException
from ipaddress import IPv4Address
import json
import os
import re
import socket
from threading import Lock
from time import monotonic

from unitree_webrtc_connect import discover_ip_sn
from unitree_webrtc_connect.multicast_scanner import FAMILY_GROUPS, MULTICAST_PORT, RECV_PORT
from unitree_webrtc_sdk.as2.video.video_client import VideoClient

from as2_camera import Camera, CameraUnavailable
from as2_config import LAN
from as2_motion import service_summary
from as2_page import ASSETS, HTML, JAVASCRIPT, WEB_DIR
from as2_webrtc import SportClient
from local_http import CONNECTION_HEADERS, LocalHandler, LocalServer


class InputError(ValueError):
    pass


def discover_on_interface(sn, source):
    """Send only the targeted AS2 query, restricted to one LAN interface."""
    interface = socket.inet_aton(source)
    groups = FAMILY_GROUPS["As2"]
    query = json.dumps({"name": "unitree_dapengche", "sn": sn}).encode()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("", RECV_PORT))
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, interface)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
        for group in groups:
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                            socket.inet_aton(group) + interface)
        for _ in range(3):
            for group in groups:
                sock.sendto(query, (group, MULTICAST_PORT))
            until = monotonic() + 1
            while (remaining := until - monotonic()) > 0:
                sock.settimeout(remaining)
                try:
                    packet, peer = sock.recvfrom(2048)
                except socket.timeout:
                    break
                try:
                    reply = json.loads(packet)
                except ValueError:
                    continue
                if isinstance(reply, dict) and str(reply.get("sn")) == sn:
                    return reply.get("ip") or peer[0]
    return None


def robot_address(target, source=""):
    if re.fullmatch(r"[A-Za-z0-9_-]{6,64}", target):
        if source:
            try:
                target = discover_on_interface(target, str(IPv4Address(source)))
            except (ValueError, OSError):
                raise InputError("无法使用该网卡。请核对电脑当前的局域网 IPv4 地址。") from None
        else:
            target = discover_ip_sn(device_type="As2", sn=target).get(target)
        if not target:
            raise InputError("未发现该序列号。请核对序列号，或改填路由器显示的设备 IP。")
    try:
        ip = IPv4Address(target)
        if any(ip in net for net in LAN):
            return str(ip)
    except ValueError:
        pass
    raise InputError("请填写机械狗的局域网 IPv4 地址或设备序列号。")


def check_signaling(ip):
    """Check the first LocalSTA handshake response, without keys or an SDP offer."""
    http = HTTPConnection(ip, 9991, timeout=4)
    try:
        http.request("POST", "/con_notify", body=b"")
        response = http.getresponse()
        data = json.loads(base64.b64decode(response.read(32768)))
        if response.status != 200 or not isinstance(data, dict) or not data.get("data1"):
            raise ValueError
    except (OSError, HTTPException, ValueError):
        raise InputError("未收到宇树 WebRTC 握手响应。请核对路由器中的设备 IP、网段和网络隔离设置。") from None
    finally:
        http.close()


class Session:
    connecting = False

    def __init__(self):
        self.lock = Lock()
        self.conn = self.sport = self.camera = None

    def close(self):
        conn = self.conn
        self.conn = self.sport = self.camera = None
        if conn:
            conn.close()

    def attach(self, conn):
        self.conn = conn
        self.sport = SportClient(connection=conn)
        self.sport.SetTimeout(2)
        self.sport.Init()
        video = VideoClient(connection=conn)
        video.SetTimeout(2)
        video.Init()
        self.camera = Camera("webrtc", client_factory=lambda _: video)

    def status(self):
        if not self.conn or not self.conn.is_connected:
            return {"connected": False}
        result = {"connected": True, "ip": self.conn.ip}
        try:
            code, data = self.sport.GetState()
            if code == 0 and isinstance(data, dict) and data.get("fsm_name"):
                return {**result, "mode": data["fsm_name"], "fsm": int(data["fsm_id"])}
            if code == 3104:
                return {**result, "warning": "GetState 超时（3104） · " + service_summary(self.conn)}
        except Exception:
            pass
        return {**result, "warning": "通道已连接，暂未收到姿态数据。"}


def connection_post(req):
    """Connection API after the hosting service has checked Host and Origin."""
    if req.path not in ("/check", "/disconnect", "/status", "/snapshot"):
        return req.json(404, {})
    session = req.server.session
    try:
        payload = req.json_body(512)
        if not isinstance(payload, dict) or not all(isinstance(v, str) for v in payload.values()):
            raise ValueError
    except (ValueError, TimeoutError):
        return req.json(400, {"error": "请求格式无效。"})
    if not session.lock.acquire(blocking=False):
        return req.json(409, {"error": "连接正在处理，请稍后重试。"})
    try:
        target = payload.get("target", "").strip()
        source = payload.get("source", "").strip()
        if req.path == "/check":
            ip = robot_address(target, source)
            check_signaling(ip)
            return req.json(200, {"ip": ip})
        if req.path == "/disconnect":
            session.close()
        elif req.path == "/snapshot":
            if not session.conn or not session.conn.is_connected:
                raise InputError("请先连接机械狗。")
            return req.reply(200, session.camera.frame(), "image/jpeg")
        req.json(200, session.status())
    except (InputError, CameraUnavailable) as error:
        req.json(400, {"error": str(error)})
    except Exception:
        req.json(502, {"error": "WebRTC 通信失败，请检查网络和设备状态后重试。"})
    finally:
        session.lock.release()


class WebRTCHandler(LocalHandler):
    response_headers = CONNECTION_HEADERS
    files = {
        "/rtc.js": ("rtc.js", JAVASCRIPT),
        "/webrtc.js": ("webrtc.js", JAVASCRIPT),
        "/webrtc.css": ("webrtc.css", "text/css"),
        **{key: ASSETS[key] for key in ("/assets/sidebar.css", "/assets/as2.css")},
    }

    def do_POST(self):
        if not self.same_origin():
            return self.json(403, {})
        return connection_post(self)

    def get(self, path):
        if path == "/rtc":
            from browser_rtc import handle
            return handle(self)
        if path == "/":
            sn = os.getenv("UNITREE_SERIAL_NUMBER", "")
            if not re.fullmatch(r"[A-Za-z0-9_-]{6,64}", sn):
                sn = ""
            source = os.getenv("UNITREE_DISCOVERY_IP", "")
            if source:
                source = str(IPv4Address(source))
            content = (WEB_DIR / "webrtc.html").read_text(encoding="utf-8")
            content = content.replace('id="target"', f'id="target" value="{sn}"')
            content = content.replace('id="source"', f'id="source" value="{source}"')
            content = content.replace('id="interface-field" hidden', 'id="interface-field"')
            page = (WEB_DIR / "index.html").read_text(encoding="utf-8").format(
                control_url="/", tabs='<a href="/" aria-current="page">局域网连接</a>',
                content=content,
                script='<link rel="stylesheet" href="/webrtc.css"><script defer src="/rtc.js"></script><script defer src="/webrtc.js"></script>',
            )
            page = page.replace("机械狗控制", "WebRTC").replace("设备配置与测试", "AS2 真机连接")
            return self.reply(200, page.encode(), HTML)
        return super().get(path)


def close_session(session):
    with session.lock:
        session.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8770)
    port = parser.parse_args().port
    # The transport uses requests for LAN signaling. Keep it off system proxies.
    os.environ["NO_PROXY"] = "*"
    with LocalServer(port, WebRTCHandler) as server:
        server.session = Session()
        server.cleanup.callback(close_session, server.session)
        server.serve("AS2 LocalSTA:")


if __name__ == "__main__":
    main()
