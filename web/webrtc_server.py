"""Loopback-only, read-only AS2 WebRTC dashboard (separate from DDS/control)."""

import argparse
import base64
import json
import os
from functools import wraps
from ipaddress import IPv4Address
from threading import Lock

import httpx
from as2_camera import Camera, CameraUnavailable
from as2_motion import service_summary
from as2_page import ASSETS, JAVASCRIPT, PAGE_HEADERS, VIEWS, VUE, template
from as2_webrtc import SportClient
from as2_webrtc.lan import SERIAL, InputError, robot_address
from browser_rtc import handle
from local_http import CONNECTION_HEADERS, LocalServer, json_body
from pydantic import TypeAdapter
from runtime_config import DIAGNOSTIC_PORT
from starlette.exceptions import HTTPException
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Route, WebSocketRoute
from unitree_webrtc_sdk.as2.video.video_client import VideoClient


def check_signaling(ip):
    """Check the first LocalSTA handshake response, without keys or an SDP offer."""
    url = f"http://{ip}:9991/con_notify"
    try:
        with httpx.stream("POST", url, headers={"Accept-Encoding": "identity"},
                          timeout=4, trust_env=False, follow_redirects=False) as response:
            body = next(response.iter_raw(32768), b"")
            data = json.loads(base64.b64decode(body))
            if response.status_code != 200 or not isinstance(data, dict) or not data.get("data1"):
                raise ValueError
    except (httpx.HTTPError, ValueError):
        raise InputError("未收到宇树 WebRTC 握手响应。请核对路由器中的设备 IP、网段和网络隔离设置。") from None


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
        video = VideoClient(connection=conn)
        for client in (self.sport, video):
            client.SetTimeout(2)
            client.Init()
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


CONNECTION_BODY = TypeAdapter(dict[str, str])


def connection_operation(operation):
    """Serialize HTTP and WebSocket access to one device session."""
    @wraps(operation)
    def endpoint(request):
        session = request.app.state.server.session
        try:
            data = json_body(request, CONNECTION_BODY)
        except ValueError:
            raise HTTPException(400, "请求格式无效。") from None
        if not session.lock.acquire(blocking=False):
            raise HTTPException(409, "连接正在处理，请稍后重试。")
        try:
            return operation(session, data)
        except (InputError, CameraUnavailable) as error:
            raise HTTPException(400, str(error)) from None
        except Exception:
            raise HTTPException(502, "WebRTC 通信失败，请检查网络和设备状态后重试。") from None
        finally:
            session.lock.release()
    return endpoint


@connection_operation
def check(session, data):
    ip = robot_address(data.get("target", "").strip(), data.get("source", "").strip())
    check_signaling(ip)
    return JSONResponse({"ip": ip})


@connection_operation
def disconnect(session, data):
    session.close()
    return JSONResponse(session.status())


@connection_operation
def status(session, data):
    return JSONResponse(session.status())


@connection_operation
def snapshot(session, data):
    if not session.conn or not session.conn.is_connected:
        raise InputError("请先连接机械狗。")
    return Response(session.camera.frame(), media_type="image/jpeg")


RTC_FILES = {
    **VUE, **VIEWS,
    "/rtc.js": ("rtc.js", JAVASCRIPT),
    "/webrtc.js": ("webrtc.js", JAVASCRIPT),
    "/webrtc.css": ("webrtc.css", "text/css"),
    **{key: ASSETS[key] for key in ("/assets/sidebar.css", "/assets/as2.css")},
}


def connection_routes():
    return [
        WebSocketRoute("/rtc", handle),
        Route("/rtc", lambda _: Response(status_code=403)),
        Route("/check", check, methods=["POST"]),
        Route("/disconnect", disconnect, methods=["POST"]),
        Route("/status", status, methods=["POST"]),
        Route("/snapshot", snapshot, methods=["POST"]),
    ]


def diagnostics(request):
    sn = os.getenv("UNITREE_SERIAL_NUMBER", "")
    source = os.getenv("UNITREE_DISCOVERY_IP", "")
    page = template("index.html",
        control_url="/", tabs='<a href="/" aria-current="page">局域网连接</a>',
        content=template("webrtc.html", sn=sn if SERIAL.fullmatch(sn) else "",
                         source=str(IPv4Address(source)) if source else ""),
        script='<link rel="stylesheet" href="/webrtc.css"><script defer src="/rtc.js"></script><script defer src="/webrtc.js"></script>',
    )
    page = page.replace("机械狗控制", "WebRTC").replace("设备配置与测试", "AS2 真机连接")
    return HTMLResponse(page)


def close_session(session):
    with session.lock:
        session.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=DIAGNOSTIC_PORT)
    port = parser.parse_args().port
    # The transport uses requests for LAN signaling. Keep it off system proxies.
    os.environ["NO_PROXY"] = "*"
    with LocalServer(port, [Route("/", diagnostics), *connection_routes()],
                     files=RTC_FILES, headers=PAGE_HEADERS | CONNECTION_HEADERS) as server:
        server.session = Session()
        server.cleanup.callback(close_session, server.session)
        server.serve("AS2 LocalSTA:")


if __name__ == "__main__":
    main()
