"""Deploy through the existing authenticated uSLAM request/reply transport."""
import base64
from contextlib import contextmanager
import hashlib
import json
import logging
import os
from pathlib import Path
import sys
import time
import uuid

from script.data import storage_wire as wire

PAIRING = Path.home() / ".config/as2/deploy.key"
# Leave space for the request envelope and both base64 encodings.
BLOCK = 5888


def transfer(link, action, paths):
    if action == "status":
        return link("status")
    if paths:
        files = {path.name: path for path in paths}
        if len(files) != len(paths):
            raise ValueError("Duplicate artifact name")
        hashes = {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in files.items()}
        missing = link("begin", action=action, files=hashes)
        print(f"Uploading {len(missing)}/{len(files)} files", flush=True)
        for name in missing:
            with files[name].open("rb") as stream:
                pos = 0
                while True:
                    block = stream.read(BLOCK)
                    if not block and pos:
                        break
                    end = link("chunk", name=name, pos=pos, block=base64.b64encode(block).decode())
                    if end != pos + len(block):
                        raise ValueError("Unexpected deployment offset")
                    pos = end
                    if not block:
                        break
    token = uuid.uuid4().hex
    print(f"Installing {action} ({token})", flush=True)
    result = link("commit", action=action, token=token)
    while result.get("token") == token and result["exit"] is None:
        time.sleep(1)
        result = link("status")
    if result.get("token") != token:
        raise RuntimeError("Lost job status. Check status --wireless before retrying.")
    if paths and not result["exit"] and result["links"].get(action) != result["release"]:
        raise RuntimeError("Release link was not updated")
    if result["exit"]:
        raise RuntimeError("Installation failed: " + result["log"])
    return result


def deploy(conn, cipher, action, paths):
    from data.library.storage_link import Wireless, USLAM_REPORT

    link = Wireless(conn, cipher, wire.DEPLOY_COMMAND, wire.DEPLOY_REPLY)
    unsubscribe = conn.subscribe(USLAM_REPORT, link.receive)
    try:
        link.open()
        return transfer(link, action, paths)
    finally:
        unsubscribe()


@contextmanager
def local_connection():
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
    from runtime.config.as2_config import local_device
    from unitree_webrtc_sdk import RobotConnection

    ip, key = local_device()
    if not ip or not key:
        raise SystemExit("Configure UNITREE_ROBOT_IP and UNITREE_AES_KEY in .env")
    logging.disable(logging.CRITICAL)
    os.environ["NO_PROXY"] = "*"
    method = "LocalAP" if ip == "192.168.12.1" else "LocalSTA"
    conn = RobotConnection(ip=ip, method=method, robot="As2", aes_key=key)
    try:
        try:
            from communication.webrtc.local_peer import connect_local
        except ModuleNotFoundError as exc:
            if exc.name != "communication.webrtc.local_peer":
                raise
            conn.connect()
        else:
            connect_local(conn, ip)
        yield conn
    finally:
        conn.close()


def run(action, paths):
    if not PAIRING.is_file():
        raise SystemExit("Pair this computer first: deploy-as2.py install-deployer (wired SSH)")
    cipher = wire.load_key(PAIRING)
    with local_connection() as conn:
        try:
            result = deploy(conn, cipher, action, paths)
        except (ConnectionError, TimeoutError) as exc:
            raise SystemExit("Lost uSLAM reply. Check status --wireless before retrying.") from exc
        print(json.dumps(result, indent=2))
