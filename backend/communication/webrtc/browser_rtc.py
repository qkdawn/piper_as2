"""Loopback signaling and SDK messages. Only the browser owns peer connections."""
import asyncio
import json
import re
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from time import monotonic, time

from runtime.config.as2_target import key_id
from runtime.config.as2_config import key_for_ip, local_device
from communication.webrtc.lan import InputError, local_address, prefer_address, robot_address
from communication.webrtc.browser_driver import BrowserConnection
from communication.http.local_http import loopback
from pydantic import BaseModel, Field, FiniteFloat, TypeAdapter, ValidationError
from starlette.websockets import WebSocket, WebSocketDisconnect
from typing_extensions import Literal, NotRequired, TypedDict
from unitree_webrtc_connect.msgs.validation import WebRTCDataChannelValidaton
from unitree_webrtc_connect.unitree_auth import (
    AesKeyRejectedError, LocalSignalingPortError, RobotBusyError, send_sdp_to_local_peer,
)


class Offer(BaseModel, strict=True, extra="forbid"):
    mode: Literal["STA-L", "AP"] = "STA-L"
    sdp: str
    target: str = Field(default_factory=lambda: local_device()[0])
    source: str = ""
    key: str = Field(default="", repr=False)


class Handshake(BaseModel, strict=True, extra="forbid"):
    validated: bool = False
    challenge: str = Field(default="", min_length=1, max_length=512)


def answer(data):
    try:
        request = Offer.model_validate(data)
    except ValidationError:
        raise InputError("无效的 WebRTC 连接请求") from None
    sdp = request.sdp
    if not sdp.startswith("v=0") or "m=application " not in sdp:
        raise InputError("缺少 WebRTC 数据通道")
    source = request.source.strip()
    ip = robot_address(request.target.strip(), source)
    key = request.key.strip() or key_for_ip(ip)
    if not re.fullmatch("[a-fA-F0-9]{32}", key):
        raise InputError("请输入 32 位十六进制密钥，或核对 .env 中的设备 IP 和密钥。")
    offer = dict(id="abcd" if request.mode == "AP" else "STA_localNetwork", type="offer", token="",
                 sdp=prefer_address(sdp, local_address(ip, source)))
    try:
        reply = json.loads(send_sdp_to_local_peer(ip, json.dumps(offer), aes_128_key=key))
    except LocalSignalingPortError:
        hint = "请先连接 AS2 热点，并核对热点 IP" if request.mode == "AP" else "请检查局域网和设备地址"
        raise InputError(f"无法访问 {ip}，{hint}") from None
    except AesKeyRejectedError:
        raise InputError("设备拒绝了 AES 密钥，请核对该台 AS2 的密钥") from None
    except RobotBusyError:
        raise InputError("已有其他客户端连接 AS2，请断开后重试") from None
    if not isinstance(reply, dict) or not str(reply.get("sdp")).startswith("v=0"):
        raise InputError("设备未接受 WebRTC 会话")
    return dict(ip=ip, mode=request.mode, ssh_key_id=key_id(key), answer=dict(type="answer", sdp=prefer_address(reply["sdp"], ip)))


class NetworkInfo(BaseModel):
    wifi: str
    busy: bool | None = None


def network(port, candidate=None, *, check_idle=True):
    route = "/browser-info" if candidate is None else f"/browser-source?port={candidate}"
    status, _, body = loopback(port, route)
    try:
        info = NetworkInfo.model_validate_json(body, strict=True)
    except ValueError as exc:
        raise OSError("本地采集服务未响应") from exc
    if status != 200 or (check_idle and info.busy is None):
        raise OSError("本地采集服务未响应")
    if check_idle and info.busy:
        raise ValueError("请先断开实时预览")
    return info.wifi


class Feedback(TypedDict):
    time: FiniteFloat
    frames: NotRequired[list[dict]]
    source: NotRequired[str | int]
    remote: NotRequired[str]


FEEDBACK = TypeAdapter(Feedback)


def packet_data(raw, channel):
    if isinstance(raw, str):
        try:
            return FEEDBACK.validate_json(raw, strict=True)
        except ValueError:
            raise InputError("浏览器反馈无效，请重新连接") from None
    # Binary SDK replies carry the original Unitree header after the browser timestamp.
    if len(raw) < 12 + int.from_bytes(raw[8:10], "little"):
        raise InputError("浏览器二进制消息头不完整")
    frame = channel.deal_array_buffer_for_normal(raw[8:])
    return dict(time=int.from_bytes(raw[:8], "little"), frames=[frame])


# Looking up a masked ICE candidate must never stall the control channel.
_routes = ThreadPoolExecutor(max_workers=1, thread_name_prefix="as2-route")


async def relay(ws: WebSocket, conn, port):
    binding = lookup = None
    last = monotonic()
    while conn.is_connected and monotonic() - last < 7:
        # Drain queued SDK commands even between inbound data frames.
        try:
            message = await asyncio.wait_for(ws.receive(), .025)
        except asyncio.TimeoutError:
            raw = None
        else:
            if message["type"] == "websocket.disconnect":
                return
            raw = message.get("bytes") or message.get("text")
            if not raw:
                raise InputError("浏览器反馈无效，请重新连接")
        packet = packet_data(raw, conn.datachannel) if raw else {}
        if raw:
            last = monotonic()
            if abs(time()*1000 - packet["time"]) > 200:
                raise InputError("浏览器反馈已过期，请重新连接")
        if "source" in packet:
            source = packet["source"]
            conn.remote = packet.get("remote", "")
            if source != binding:
                if lookup:
                    lookup.cancel()
                binding, lookup = source, None
                conn.source = source if isinstance(source, str) else ""
            if type(source) is int and 0 < source < 65536 and port and not (lookup or conn.source):
                lookup = _routes.submit(network, port, source, check_idle=False)
        if lookup and lookup.done():
            with suppress(OSError, ValueError):
                conn.source = lookup.result()
            lookup = None
        frames = await asyncio.to_thread(conn.exchange, packet.get("frames", []))
        if frames:
            await ws.send_json(dict(frames=frames, time=round(time()*1000)))


def require_owner(session, owner):
    if session.socket_owner is not owner:
        raise InputError("连接已取消")


def attach(session, owner, offer, ssh_key_id=None):
    with session.lock:
        require_owner(session, owner)
        conn = BrowserConnection(offer["ip"], offer.get("mode", "STA-L"), offer.get("serial"))
        conn.ssh_key_id = ssh_key_id
        session.attach(conn)
        return conn


def release(session, owner):
    # A disconnect may already have admitted a replacement while this socket drained.
    with session.lock:
        if session.socket_owner is owner:
            session.close()


async def serve(ws: WebSocket, server, session):
    owner = object()
    # HTTP requests can hold this lock during a blocking SDK operation.
    if not session.lock.acquire(blocking=False):
        raise InputError("连接正在处理，请稍后重试。")
    try:
        if any(s.socket_owner is not None or s.conn for s in (server.session, server.diagnostics)):
            raise InputError("已有连接，请先断开")
        session.socket_owner = owner
    finally:
        session.lock.release()
    try:
        data = await asyncio.wait_for(ws.receive_json(), 10)
        require_owner(session, owner)
        if isinstance(data, dict) and data.get("mode") == "STA-T":
            if session is not server.session:
                raise InputError("请在工作台顶部选择远程连接")
            from communication.webrtc.remote import negotiate
            offer = await negotiate(ws, data, lambda: require_owner(session, owner))
        else:
            offer = await asyncio.to_thread(answer, data)
        del data
        require_owner(session, owner)
        ssh_key_id = offer.pop("ssh_key_id", None)
        await ws.send_json(offer)
        for _ in range(3):
            try:
                message = Handshake.model_validate(await asyncio.wait_for(ws.receive_json(), 15))
            except asyncio.TimeoutError:
                raise InputError("WebRTC 数据通道验证超时，请检查中继和网络状态") from None
            except ValueError:
                raise InputError("无效的设备握手") from None
            require_owner(session, owner)
            if message.validated == bool(message.challenge):
                raise InputError("无效的设备握手")
            if message.validated:
                break
            await ws.send_json(dict(response=WebRTCDataChannelValidaton.encrypt_key(message.challenge)))
        else:
            raise InputError("设备验证失败")
        conn = await asyncio.to_thread(attach, session, owner, offer, ssh_key_id)
        await ws.send_json(dict(connected=True, ip=conn.ip, link_mode=conn.link_mode, serial=conn.serial_number))
        await relay(ws, conn, getattr(server, "sensor_port", None))
    finally:
        await asyncio.to_thread(release, session, owner)


async def handle(ws: WebSocket, *, session_name):
    await ws.accept()
    try:
        server = ws.app.state.server
        await serve(ws, server, getattr(server, session_name))
    except WebSocketDisconnect:
        return
    except Exception as exc:
        error = str(exc) if isinstance(exc, InputError) else "WebRTC 通信失败，请检查网络、密钥和设备状态"
        with suppress(WebSocketDisconnect, OSError, RuntimeError):
            await ws.send_json(dict(error=error))
    finally:
        with suppress(WebSocketDisconnect, OSError, RuntimeError):
            await ws.close()
