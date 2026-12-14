"""Private Zenoh queryables for one paired AS2. No DDS or WebRTC dependency."""
from ipaddress import IPv4Address
import json
from pathlib import Path
import threading

import zenoh

KEY = "as2/capture/v1"
BLOCK = 1024 * 1024


def session(keys, host, wifi=None, port=7448):
    role = "connect" if wifi else "listen"
    endpoint = f"tls/{IPv4Address(host)}:{port}"
    if wifi:
        endpoint += f"#bind={IPv4Address(wifi)}:0"
    tls = {"enable_mtls": True, "root_ca_certificate": str(keys/"ca.pem"),
           role + "_certificate": str(keys/"cert.pem"), role + "_private_key": str(keys/"key.pem")}
    config = {"mode": "client" if wifi else "peer",
              "scouting": {"multicast": {"enabled": False}, "gossip": {"enabled": False}},
              "transport": {"link": {"tls": tls}},
              role: {"endpoints": [endpoint]}}
    if wifi:
        config["connect"].update(timeout_ms=3500, exit_on_failure=True)
    return zenoh.open(zenoh.Config.from_json5(json.dumps(config)))


def serve(peer, command):
    def respond(query):
        try:
            if query.payload is None or len(query.payload) > 512:
                raise ValueError("invalid request")
            args = json.loads(bytes(query.payload))
            if not isinstance(args, list) or not 1 <= len(args) <= 4:
                raise ValueError("invalid arguments")
            result = command(*args)
            data = result if isinstance(result, bytes) else json.dumps(result).encode()
            query.reply(KEY, data)
        except ValueError as exc:
            query.reply_err(str(exc).encode()[:256])
        except Exception:
            query.reply_err(b"capture failed")
    return peer.declare_queryable(KEY, respond, complete=True)


def query(peer, *args):
    try:
        replies = peer.get(KEY, payload=json.dumps(args).encode(), timeout=8)
        for reply in replies:
            if reply.ok is not None:
                return bytes(reply.ok.payload)
            raise ValueError(bytes(reply.err.payload).decode(errors="replace"))
    except zenoh.ZError as exc:
        raise ConnectionError("Zenoh 连接中断") from exc
    raise ConnectionError("未收到机载 Zenoh 回复")


if __name__ == "__main__":
    import task
    keys = Path(__file__).resolve().parent
    with session(keys, "192.168.123.18") as peer:
        handle = serve(peer, task.command)
        threading.Event().wait()
