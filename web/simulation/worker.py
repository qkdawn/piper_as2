"""One local physics engine per subprocess. The only input is the parent pipe."""
import json
import queue
import sys
import threading
import time
import uuid

from .physics import Drop


class Session:
    def __init__(self):
        self.sim = Drop()
        self.reset()

    def reset(self):
        self.sim.reset()
        self.instance = uuid.uuid4().hex
        self.running = False
        self.speed = 1.0

    def schedule(self, now):
        self.start = now
        self.at_frame = self.sim.frame

    def tick(self, now):
        if self.running:
            due = self.at_frame + int((now - self.start) * self.speed / self.sim.dt)
            count = due - self.sim.frame
            if count > 0:
                # Bound work after computer sleep or long scheduling stalls.
                self.sim.step(min(count, 100))
                if count > 100:
                    self.schedule(now)

    def command(self, op):
        if op == "reset":
            self.reset()
        elif op in ("resume", "slow"):
            self.running = True
            self.speed = .2 if op == "slow" else 1.
            self.schedule(time.monotonic())
        elif op == "pause":
            self.running = False
        elif op == "step":
            if self.running:
                return {"error": "请先暂停再单步"}
            self.sim.step()
        elif op != "state":
            return {"error": "无效操作"}
        return dict(self.sim.observe(), instance=self.instance, speed=self.speed,
                    status="running" if self.running else "paused")


def main():
    inbox = queue.Queue()

    def read():
        try:
            for line in sys.stdin:
                inbox.put(line.strip())
        finally:
            inbox.put(None)

    session = Session()
    threading.Thread(target=read, daemon=True).start()
    while True:
        try:
            op = inbox.get(timeout=.006 if session.running else None)
        except queue.Empty:
            session.tick(time.monotonic())
            continue
        if op is None:
            return
        session.tick(time.monotonic())
        print(json.dumps(session.command(op), allow_nan=False), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(json.dumps({"fatal": str(exc)}), flush=True)
        raise SystemExit(1)
