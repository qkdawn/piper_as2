"""Smoke test the two default ports. Only stop a service started by this test."""
from http.client import HTTPConnection
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
CMD = [sys.executable, "-B", "-u", "-X", "utf8", "script/offline-demo.py"]


def request(port, path, status=200, data=None):
    conn = HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        conn.request("GET" if data is None else "POST", path, data, {
            "Origin": f"http://127.0.0.1:{port}", "Content-Type": "application/json"})
        res = conn.getresponse()
        assert res.status == status, (port, path, res.status)
        return res.read()
    finally:
        conn.close()


def cycle():
    with subprocess.Popen(CMD, cwd=ROOT, stdout=subprocess.PIPE) as proc:
        if not proc.stdout.readline().startswith(b"Offline http://"):
            raise RuntimeError("启动失败，请确认演示未在运行且本机端口可用")
        try:
            home = request(8765, "/")
            assert "离线".encode() in home and "去回放".encode() in home
            assert home.count(b'aria-disabled="true"') == 3
            for route in ("/real", "/camera"):
                assert "设备连接已关闭".encode() in request(8765, route)
            request(8765, "/live/enable", 403, b"")
            request(8780, "/start", 403, b"")
            request(8780, "/", 302)
            assert request(8780, "/?replay=latest").count(b'aria-disabled="true"') == 3
            assert json.loads(request(8765, "/api/state"))["active"] is False
            state = json.loads(request(8765, "/api/simulation", data=b'{"op":"start"}'))
            assert state["source"] == "mujoco" and state["valid"]
        finally:
            if proc.poll() is None:
                subprocess.run([*CMD, "--stop"], cwd=ROOT, check=True, timeout=20)
            assert proc.wait(timeout=10) == 0


if __name__ == "__main__":
    for _ in range(2):
        cycle()
    print("PASS: restart, replay, offline boundaries, physics shutdown")
