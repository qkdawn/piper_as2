"""Loopback signaling and SDK messages. Only the browser owns peer connections."""
from contextlib import suppress
from concurrent.futures import ThreadPoolExecutor
import json
import re
from time import monotonic, time

from simple_websocket import Server, ConnectionClosed
from unitree_webrtc_connect.msgs.validation import WebRTCDataChannelValidaton
from unitree_webrtc_connect.unitree_auth import send_sdp_to_local_peer

from as2_config import key_for_ip, local_device
from as2_webrtc.lan import local_address, prefer_address
from browser_driver import BrowserConnection
from local_http import loopback
from webrtc_server import InputError, robot_address


def answer(data):
    sdp = data["sdp"]
    if not isinstance(sdp, str) or not sdp.startswith("v=0") or "m=application " not in sdp:
        raise InputError("缺少 WebRTC 数据通道")
    source = data.get("source", "").strip()
    ip = robot_address(data.get("target", local_device()[0]).strip(), source)
    key = data.get("key", "").strip() or key_for_ip(ip)
    if not re.fullmatch("[a-fA-F0-9]{32}", key):
        raise InputError("请输入 32 位十六进制密钥，或核对 .env 中的设备 IP 和密钥。")
    offer = dict(id="STA_localNetwork", type="offer", token="", sdp=prefer_address(sdp, local_address(ip, source)))
    reply = json.loads(send_sdp_to_local_peer(ip, json.dumps(offer), aes_128_key=key))
    if not isinstance(reply, dict) or not str(reply.get("sdp")).startswith("v=0"):
        raise InputError("设备未接受 WebRTC 会话")
    return dict(ip=ip, answer=dict(type="answer", sdp=prefer_address(reply["sdp"], ip)))


def network(port, candidate=None, *, check_idle=True):
    route = "/browser-info" if candidate is None else f"/browser-source?port={candidate}"
    status, _, body = loopback(port, route)
    try:
        info = json.loads(body)
        if status != 200 or not isinstance(info.get("wifi"), str):
            raise OSError("本地采集服务未响应")
    except (AttributeError, ValueError) as exc:
        raise OSError("本地采集服务未响应") from exc
    if check_idle and info.get("busy"):
        raise ValueError("请先断开实时预览")
    return info["wifi"]


def packet_data(raw):
    if isinstance(raw, str):
        return json.loads(raw)
    # Binary SDK replies carry the original Unitree header after the browser timestamp.
    end = 12 + int.from_bytes(raw[8:10], "little")
    if end > len(raw):
        raise InputError("浏览器二进制消息头不完整")
    frame = json.loads(raw[12:end])
    frame["data"]["data"] = raw[end:]
    return dict(time=int.from_bytes(raw[:8], "little"), frames=[frame])


# Looking up a masked ICE candidate must never stall the control channel.
_routes = ThreadPoolExecutor(max_workers=1, thread_name_prefix="as2-route")


def relay(ws, conn, port):
    binding = lookup = None
    last = monotonic()
    while conn.is_connected and monotonic() - last < 7:
        raw = ws.receive(timeout=.025)
        packet = packet_data(raw) if raw else {}
        if raw:
            last = monotonic()
            if abs(time()*1000 - packet["time"]) > 200:
                raise InputError("浏览器反馈已过期，请重新连接")
        if "source" in packet:
            source = packet["source"]
            conn.remote = packet.get("remote", "")
            if source != binding:
                binding, lookup = source, None
                conn.source = source if isinstance(source, str) else ""
            if type(source) is int and 0 < source < 65536 and port and not (lookup or conn.source):
                lookup = _routes.submit(network, port, source, check_idle=False)
        if lookup and lookup.done():
            with suppress(OSError, ValueError):
                conn.source = lookup.result()
            lookup = None
        frames = conn.exchange(packet.get("frames", []))
        if frames:
            ws.send(json.dumps(dict(frames=frames, time=round(time()*1000))))


def serve(ws, server):
    session = server.session
    with session.lock:
        if session.connecting or session.conn:
            raise InputError("已有连接，请先断开")
        session.connecting = True
    try:
        offer = answer(json.loads(ws.receive(timeout=10)))
        ws.send(json.dumps(offer))
        for _ in range(3):
            message = json.loads(ws.receive(timeout=15))
            if message.get("validated") is True:
                break
            challenge = message["challenge"]
            if not isinstance(challenge, str) or not 0 < len(challenge) <= 512:
                raise InputError("无效的设备握手")
            ws.send(json.dumps(dict(response=WebRTCDataChannelValidaton.encrypt_key(challenge))))
        else:
            raise InputError("设备验证失败")
        conn = BrowserConnection(offer["ip"])
        with session.lock:
            session.attach(conn)
        ws.send(json.dumps(dict(connected=True, ip=conn.ip)))
        relay(ws, conn, getattr(server, "sensor_port", None))
    finally:
        with session.lock:
            session.connecting = False
            session.close()


def handle(req):
    if not req.same_origin() or req.headers.get("Upgrade", "").lower() != "websocket":
        return req.reply(403)
    env = {"HTTP_" + k.upper().replace("-", "_"): v for k, v in req.headers.items()}
    req.close_connection = True
    req.connection.settimeout(None)
    ws = Server.accept({**env, "werkzeug.socket": req.connection}, max_message_size=1048576)
    try:
        serve(ws, req.server)
    except ConnectionClosed:
        pass
    except Exception as exc:
        error = str(exc) if isinstance(exc, InputError) else "WebRTC 通信失败，请检查网络、密钥和设备状态"
        with suppress(ConnectionClosed, OSError):
            ws.send(json.dumps(dict(error=error)))
    finally:
        with suppress(ConnectionClosed, OSError):
            ws.close()
