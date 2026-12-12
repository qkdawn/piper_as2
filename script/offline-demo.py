"""One loopback dashboard and a replay-only child. Never read a device profile."""
import argparse
import os
from pathlib import Path
import runpy
import subprocess
import sys
import threading
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
MARKER = ROOT / ".cache/lab/offline.run"
REPLAY = ROOT / ".venv-dds310/Scripts/python.exe"


def replay():
    module = runpy.run_path(str(ROOT / "script/as2-sensors.py"))

    class Server(module["ThreadingHTTPServer"]):
        allow_reuse_address = os.name != "nt"

    with Server(("127.0.0.1", 8780), module["Handler"]) as server:
        server.center = module["Center"]({})
        server.replay_only = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            print("READY", flush=True)
            sys.stdin.read()  # EOF when the parent stops, including an unexpected exit
        finally:
            server.shutdown()
            server.center.stop()


def run(app, token):
    if not REPLAY.is_file():
        raise SystemExit("缺少 .venv-dds310，请先准备传感器回放环境")
    proc = subprocess.Popen(
        [str(REPLAY), "-E", "-s", "-B", "-u", "-X", "utf8", str(Path(__file__).resolve()),
         "--replay-child"], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    stop = MARKER.with_name("stop-" + token)
    try:
        if proc.stdout.readline().strip() != b"READY":
            raise SystemExit("回放启动失败，请检查依赖和端口 8780")
        MARKER.parent.mkdir(parents=True, exist_ok=True)
        tmp = MARKER.with_name(token + ".tmp")
        tmp.write_text(token, encoding="ascii")
        tmp.replace(MARKER)
        threading.Thread(target=app.serve_forever, daemon=True).start()
        try:
            print("Offline http://127.0.0.1:8765/lab   Replay http://127.0.0.1:8780/", flush=True)
            while not stop.exists():
                if proc.poll() is not None:
                    raise SystemExit("回放服务意外退出，已停止离线平台")
                time.sleep(.2)
        finally:
            app.shutdown()
    finally:
        try:
            proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()


def current():
    try:
        return MARKER.read_text("ascii")
    except FileNotFoundError:
        return None


def stop_demo():
    value = current()
    if value is None:
        print("没有本项目启动的离线演示")
        return
    token = uuid.UUID(hex=value).hex
    MARKER.with_name("stop-" + token).touch()
    for _ in range(100):
        time.sleep(.1)
        if current() != token:
            print("离线演示已停止")
            return
    raise SystemExit("未收到退出确认，请检查启动窗口。未强制结束任何进程。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--stop", action="store_true")
    mode.add_argument("--replay-child", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.stop:
        return stop_demo()
    if args.replay_child:
        return replay()
    sys.path.insert(0, str(ROOT / "web"))
    from dashboard import make_server

    token = uuid.uuid4().hex
    try:
        with make_server(8765, offline=True) as app:
            try:
                run(app, token)
            except KeyboardInterrupt:
                pass
            finally:
                app.control.close()
                app.session.close()
    finally:
        if current() == token:
            MARKER.unlink()
        MARKER.with_name("stop-" + token).unlink(missing_ok=True)


if __name__ == "__main__":
    main()
