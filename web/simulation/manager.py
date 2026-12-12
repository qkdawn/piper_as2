"""Serialized, bounded command exchange with an isolated MuJoCo worker."""
import json
import os
import queue
import subprocess
import threading

from .assets import ROOT

PYTHON = ROOT / ".venv-sim" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
SETUP = "请按 docs/development-progress.md 准备 .venv-sim 和模型资源"


def _read(stream, replies):
    try:
        for line in stream:
            replies.put(line)
    finally:
        replies.put(None)


class Simulation:
    def __init__(self, python=PYTHON):
        self.python = python
        self.lock = threading.Lock()
        self.process = None
        self.instance = None
        self.closed = False

    def _start(self):
        if not self.python.is_file():
            raise FileNotFoundError(SETUP)
        self.process = subprocess.Popen(
            [str(self.python), "-E", "-s", "-B", "-u", "-X", "utf8", "-m", "simulation.worker"],
            cwd=ROOT / "web", stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
            encoding="utf-8", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.replies = queue.Queue()
        self.reader = threading.Thread(target=_read, args=(self.process.stdout, self.replies), daemon=True)
        self.reader.start()

    def _stop(self):
        proc, self.process = self.process, None
        self.instance = None
        if proc is None:
            return
        try:
            proc.stdin.close()
        except OSError:  # Windows can return EINVAL on a terminated child's pipe.
            pass
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)
        self.reader.join(timeout=1)
        proc.stdout.close()

    def close(self):
        with self.lock:
            self.closed = True
            self._stop()

    def request(self, op, instance=None):
        stopped = dict(source="mujoco", status="stopped", valid=False)
        with self.lock:
            if self.closed:
                return 503, dict(stopped, error="服务已关闭")
            if op not in ("start", "state", "resume", "pause", "slow", "step", "reset", "stop"):
                return 400, {"error": "无效仿真命令"}
            if op not in ("start", "state") and (not self.instance or instance != self.instance):
                return 409, {"error": "仿真实例已改变，请刷新状态"}
            if op == "stop":
                self._stop()
                return 200, stopped
            try:
                starting = self.process is None
                if starting:
                    if op != "start":
                        return 200, stopped
                    self._start()
                proc = self.process
                proc.stdin.write(("state" if op == "start" else op) + "\n")
                proc.stdin.flush()
                line = self.replies.get(timeout=20 if starting else 2)
                if line is None:
                    raise OSError("物理进程意外退出")
                reply = json.loads(line)
                if "fatal" in reply:
                    raise OSError(reply["fatal"])
                if "error" in reply:
                    return 409, reply
                self.instance = reply["instance"]
                return 200, reply
            except (OSError, ValueError, KeyError, queue.Empty) as exc:
                self._stop()
                reason = str(exc) or "物理进程超时"
                return 503, dict(stopped, error=f"{reason}。{SETUP}" if reason != SETUP else reason)
