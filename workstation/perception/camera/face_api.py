"""Short-lived AS2 camera session and current-user face templates."""
import asyncio
from base64 import b64encode
from contextlib import suppress
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
from uuid import UUID, uuid4
import zlib

import numpy as np
from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketState

from communication.webrtc.ssh_relay import resolve
from runtime.config.runtime_config import ROOT
from runtime.workers.worker_io import launch, stop_worker
from scripts.deployment import ssh
from scripts.deployment.orin_sudo import _dpapi

router = APIRouter(prefix="/api/faces")
LIBRARY = Path.home() / ".config/as2/faces"
WORKER = ROOT / "onboard/perception/face_enroll.py"


@router.get("")
def people():
    records = []
    try:
        for path in LIBRARY.glob("*.face"):
            data = json.loads(_dpapi(path.read_bytes(), protect=False))
            records.append({k: data[k] for k in ("id", "created", "name", "samples", "checks", "mean")})
    except (KeyError, OSError, ValueError):
        raise HTTPException(500, "当前 Windows 用户无法读取人脸库") from None
    return sorted(records, key=lambda r: r["created"], reverse=True)


@router.delete("/{person}")
def remove(person: UUID, request: Request):
    if request.headers.get("origin") != "http://" + request.headers["host"]:
        raise HTTPException(403, "请在本机工作台删除")
    try:
        (LIBRARY / f"{person}.face").unlink()
    except FileNotFoundError:
        raise HTTPException(404, "记录已不存在") from None
    except OSError:
        raise HTTPException(500, "无法删除人脸记录") from None
    return {"deleted": True}


def store(record):
    LIBRARY.mkdir(parents=True, exist_ok=True)
    private = _dpapi(json.dumps(record).encode(), protect=True)
    path = LIBRARY / (record["id"] + ".face")
    temp = path.with_suffix(".tmp")
    try:
        temp.write_bytes(private)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


class Enrollment:
    def __init__(self):
        self.phase = "preview"
        self.total = np.zeros(512)
        self.samples = self.checks = 0
        self.mean = self.low = self.high = None

    def observe(self, frame):
        faces = frame["faces"]
        vectors = [face.pop("embedding", None) for face in faces]
        similarity = None
        if len(vectors) == 1 and vectors[0] is not None:
            v = np.asarray(vectors[0])
            if v.shape != (512,) or not np.isfinite(v).all():
                raise ValueError("机载特征格式异常")
            if self.phase == "capture":
                self.total += v
                self.samples += 1
            elif self.phase == "verify":
                similarity = float(np.clip(self.total @ v, -1, 1))
                self.checks += 1
                if self.checks == 1:
                    self.low = self.high = self.mean = similarity
                else:
                    self.low = min(self.low, similarity)
                    self.high = max(self.high, similarity)
                    self.mean += (similarity - self.mean) / self.checks
        return dict(**frame, phase=self.phase, samples=self.samples, checks=self.checks,
                    similarity=similarity, mean=self.mean, min=self.low, max=self.high)

    def command(self, msg):
        action = msg.get("action")
        if action == "reset":
            self.__init__()
        elif action == "capture" and self.phase == "preview":
            self.phase = "capture"
        elif action == "verify" and self.phase == "capture" and np.linalg.norm(self.total):
            self.total /= np.linalg.norm(self.total)
            self.phase = "verify"
        elif action == "save" and self.phase == "verify" and self.checks:
            name = msg.get("name")
            if not isinstance(name, str) or not 1 <= len(name.strip()) <= 64:
                raise ValueError("请输入 1 至 64 个字符的姓名")
            return dict(id=str(uuid4()), name=name.strip(), created=datetime.now(timezone.utc).isoformat(),
                        model="buffalo_l/w600k_r50", embedding=self.total.tolist(),
                        samples=self.samples, checks=self.checks, mean=self.mean)
        else:
            raise ValueError("请检查当前录入阶段和有效帧数")


def start_worker(target):
    options = ssh.tunnel_options(target) if target else ssh.wired_bind()
    source = b64encode(zlib.compress(WORKER.read_bytes())).decode()
    # Send trusted worker code only. No client strings enter the remote command.
    command = ("ulimit -c 0; cd ~/as2_platform/models/buffalo_l && "
               "exec env OPENBLAS_NUM_THREADS=1 nice -n 10 python3 -u -c "
               f"\"import base64,zlib;exec(zlib.decompress(base64.b64decode('{source}')))\"")
    return launch([ssh.SSH[0], *options, *ssh.SSH[1:], command], stderr=subprocess.DEVNULL)


@router.websocket("/enroll")
async def enroll(ws: WebSocket):
    await ws.accept()
    server = ws.app.state.server
    owner = server.session
    peer = owner.conn
    state = Enrollment()
    worker = None
    frame = control = None
    try:
        target = await resolve(peer, server.server_port) if peer is not None else None
        worker = await asyncio.to_thread(start_worker, target)
        frame = asyncio.create_task(asyncio.to_thread(worker.stdout.readline))
        control = asyncio.create_task(ws.receive_json())
        while True:
            ready, _ = await asyncio.wait({frame, control}, return_when=asyncio.FIRST_COMPLETED)
            if owner.conn is not peer or (peer is not None and not peer.is_connected):
                raise ValueError("AS2 连接已变化，请重新打开相机")
            if frame in ready:
                line = frame.result()
                if not line:
                    raise ValueError("无法获取机载画面，请检查 SSH 和机载 buffalo_l 模型")
                data = json.loads(line)
                if "error" in data:
                    raise ValueError(data["error"])
                await ws.send_json(state.observe(data))
                frame = asyncio.create_task(asyncio.to_thread(worker.stdout.readline))
            if control in ready:
                msg = control.result()
                if not isinstance(msg, dict):
                    raise ValueError("无效录入请求")
                try:
                    record = state.command(msg)
                    if record:
                        await asyncio.to_thread(store, record)
                        await ws.send_json({"saved": True})
                        return
                except ValueError as exc:
                    await ws.send_json({"error": str(exc)})
                except OSError:
                    await ws.send_json({"error": "无法加密保存，请检查 Windows 账户与目录权限"})
                control = asyncio.create_task(ws.receive_json())
    except WebSocketDisconnect:
        pass
    except ValueError as exc:
        await ws.send_json({"error": str(exc)})
    except (OSError, subprocess.SubprocessError, ssh.WiredUnavailable):
        await ws.send_json({"error": "请连接已配对的 AS2 或检查机载直连网线与 SSH 配置"})
    finally:
        pending = [task for task in (frame, control) if task is not None]
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        if worker:
            await asyncio.to_thread(stop_worker, worker)
        # The browser closes its end immediately on save or cancellation.
        if ws.application_state == WebSocketState.CONNECTED:
            with suppress(WebSocketDisconnect):
                await ws.close()
