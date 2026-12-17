"""Exercise the mission interface in separate cold-start processes (run-unitree.sh --teach-trial)."""
from contextlib import redirect_stdout
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import queue
import sys
import time

import numpy as np

from as2_localization.mission import Mission
from as2_localization.runtime import isolated_ros, services
from as2_localization.tracking import configure
from bench_courses import Course


def fixture(kind):
    room = Course("T09")
    room.key = kind
    room.supports = []
    if kind in ("ramp", "stairs", "levels"):
        rise, run, width, far = .24, 2.4, 1.49, 6.5
        if kind == "levels":
            # A continuous grade between two landings. Recesses break up the
            # long parallel walls. Geometry is consumed only by the simulator.
            rise, run, width, far = 2.7, 27., 3.99, 37.
            room.wall_height = 4.5
            room.boxes = [(-3.1,-4.1,37.1,-4.), (-3.1,4.,37.1,4.1),
                          (-3.1,-4.,-3.,4.), (37.,-4.,37.1,4.),
                          (2.,3.,3.,4.), (7.,-4.,9.,-3.), (13.,2.8,14.,4.),
                          (17.,-4.,18.,-2.9), (23.,3.,25.,4.), (29.,-4.,30.,-3.)]
        if kind != "stairs":
            # One convex hull, so the join has no hidden box edge that can
            # strike a foot. The inclined face intersects the floor at x=1.
            room.decks = [[(x, y, z) for y in (-width, width) for x, z in
                           ((0., -rise/run), (1.+run, rise), (far, rise),
                            (far, -.2), (0., -.2))]]
        else:
            for i in range(6):
                h = (i+1)*rise/6
                room.supports.append(((1.2+.4*i, 0., h/2), (.2, 1.49, h/2), 0.))
            room.supports.append(((4.95, 0., rise/2), (1.55, 1.49, rise/2), 0.))
    elif kind == "gate":
        room.boxes += [(2., -1.5, 2.5, -.8), (2., .8, 2.5, 1.8)]
    elif kind != "flat":
        raise ValueError(kind)
    geometry = [room.boxes, room.supports, getattr(room, "decks", [])]
    if hasattr(room, "wall_height"):
        geometry.append(room.wall_height)
    room.version = hashlib.sha256(json.dumps(geometry).encode()).hexdigest()
    return room


def trial(work, kind, task):
    room = fixture(kind)
    work.mkdir(parents=True, exist_ok=True)
    inbox = queue.SimpleQueue()
    teach = task == "teach"
    trace = []
    if not teach:
        doc = json.loads((work/"route.json").read_text())
        route = [[p[1], p[2], p[3], p[6], doc["stops"].get(str(i))]
                 for i in doc["keys"] for p in [doc["samples"][i]]]

    def send(op, **args):
        inbox.put(dict(op=op, **args))

    class Trial(Mission):
        started = paused = blocked = None
        resumed = False

        def report(self):
            frame = super().report()
            state = frame["phase"]
            t = frame["frame"]
            trace.append(dict(wall=time.monotonic(), **{k: frame.get(k) for k in
                         ("frame", "phase", "pose", "truth", "contacts", "note", "cmd", "speed",
                          "localized", "registration", "completed", "loop", "replans", "marks")}))
            if self.lio and hasattr(self.lio, "sensor_pose"):
                trace[-1]["lioZ"] = float(self.lio.sensor_pose[2, 3])
            if t > 1200:
                send("exit")
            elif teach:
                if self.grid and self.started is None:
                    self.started = t
                if self.started is not None and not self.saving:
                    elapsed = t-self.started
                    drive_ticks = 980 if kind == "levels" else 130
                    if elapsed < drive_ticks:
                        send("drive", velocity=[.35, 0., 0.], down=False)
                    elif kind in ("ramp", "stairs", "levels") and elapsed < drive_ticks+30:
                        send("drive", velocity=[0., 0., .52], down=False)
                    else:
                        send("pause")
                        send("save_map")
            elif self.started is None:
                if state == "ready":
                    self.started = t
                    if task in ("closed", "static"):
                        send("crate", point=[2.25, 0.])
                    send("repeat", route=route, loops=2 if task == "loops" else 1, back=False)
            else:
                send("ping")
                elapsed = t-self.started
                if task == "loss":
                    # Fail ICP candidates only. Keep FAST-LIO, sensor streams,
                    # controller and the normal rejection deadline untouched.
                    if elapsed == 20:
                        self.lio.locator._align = lambda scan, seed: None
                    if state == "blocked" and not self.resumed:
                        if self.blocked is None:
                            self.blocked = t
                        if t-self.blocked >= 15:
                            send("relocalize")
                        return frame
                    if state == "localizing" and "_align" in vars(self.lio.locator):
                        del self.lio.locator._align
                    if state == "paused" and frame["localized"] and not self.resumed:
                        self.resumed = True
                        send("resume")
                if task == "crossing" and 18 <= elapsed <= 65:
                    send("crate", point=[2.25, (elapsed-40)*.055] if elapsed < 65 else None)
                if task == "interrupt":
                    if elapsed == 24:
                        send("pause")
                    if 37 <= elapsed < 45 and state in ("manual", "paused"):
                        send("drive", velocity=[0., .1, 0.], down=False)
                    if elapsed >= 56 and state == "paused":
                        send("resume")
                if state == "blocked" and task == "closed" and not self.resumed:
                    if self.blocked is None:
                        self.blocked = t
                    if t-self.blocked >= 15:
                        send("crate", point=None)
                        send("resume")
                        self.resumed = True
                elif state in ("arrived", "blocked"):
                    send("exit")
            return frame

    with isolated_ros():
        node = Trial("teach" if teach else "localization", work, room)
        with services(node, work, partial(configure, diagnostics=node.nav_params)) as children:
            try:
                with open(os.devnull, "w") as sink, redirect_stdout(sink):
                    node.loop(children, inbox, False, [])
            except RuntimeError as error:
                trace.append(dict(frame=node.iteration, phase="failed", note=str(error),
                                  contacts=node.plant.contacts, wall=time.monotonic(),
                                  truth=node.plant.d.qpos.tolist(), localized=False))
                raise
            finally:
                (work/(task+".json")).write_text(json.dumps(trace, ensure_ascii=False))
                np.save(work/(task+".npy"), np.asarray(node.plant.truth))
                if trace:
                    print(task, trace[-1], flush=True)


if __name__ == "__main__":
    if os.environ.get("AS2_NAV_BENCH") != "1" or os.environ.get("AS2_SIM_BASE") != "unitree":
        raise RuntimeError("Use run-unitree.sh --teach-trial")
    trial(Path(sys.argv[1]), *sys.argv[2:])
