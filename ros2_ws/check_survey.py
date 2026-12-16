"""Run `python3 ros2_ws/check_survey.py` in WSL. All mission artifacts use a fresh directory."""
import base64
from contextlib import contextmanager
import hashlib
import json
import math
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import time


@contextmanager
def mission(work, *args):
    launcher = sys.argv[1] if len(sys.argv) > 1 else Path(__file__).with_name("run-offline.sh")
    command = ["bash", launcher, "--lyrical", "mission", "--work", work, *args]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        def send(op, **fields):
            print(json.dumps(dict(op=op, **fields)), file=proc.stdin, flush=True)

        def until(phase, ready=lambda frame: True, timeout=60):
            deadline = time.monotonic() + timeout
            last = {}
            while time.monotonic() < deadline:
                if not select.select([proc.stdout], [], [], 5)[0]:
                    continue
                line = proc.stdout.readline()
                if not line:
                    break
                if not line.startswith("AS2 "):
                    continue
                last = json.loads(line[4:])
                assert last["contacts"] == 0
                if last.get("note") and "观测不足" in last["note"]:
                    raise RuntimeError(last["note"])
                if last["phase"] == phase and ready(last):
                    print(phase, last["frame"], last["truth"], last["localized"], flush=True)
                    return last
            raise RuntimeError(f"Expected {phase}, got {last.get('phase')} {last.get('note')}")

        try:
            yield send, until
        finally:
            if proc.poll() is None:
                send("exit")
            proc.communicate(timeout=16)
        assert proc.returncode == 0


def check_occupancy(work):
    original = (work / "room.pgm").read_bytes().split(b"\n", 3)[3]
    frame = json.loads((work / "seed.json").read_text())
    reloaded = base64.b64decode(frame["map"]["cells"])
    assert original.count(205) == reloaded.count(255) > 0


def check_pose(frame, origin):
    # Each survey initializes its map at the first stationary scan.
    x, y, yaw = origin["truth"]
    dx, dy = frame["truth"][0]-x, frame["truth"][1]-y
    relative = dx*math.cos(yaw)+dy*math.sin(yaw), dy*math.cos(yaw)-dx*math.sin(yaw)
    assert frame["registrations"] > 0 and math.dist(frame["pose"][:2], relative) < .2


def check(work):
    with mission(work) as (send, until):
        initial = until("unmapped", lambda f: f["frame"] > 42)
        assert initial["travel"] == initial["speed"] == initial["registrations"] == initial["maps"] == 0
        assert not initial["localized"] and not initial["autoSurvey"] and "map" not in initial
        assert not (work / "room.yaml").exists() and not (work / "mapping.yaml").exists()
        send("drive", velocity=[.3, 0., 0.], gait="walk", down=False)
        moved = until("unmapped", lambda f: f["travel"] > .06 and f["speed"] < .001)
        send("survey")
        mapping = until("mapping", lambda f: f["manualMapping"] and f.get("map"))
        assert not mapping["localized"] and math.dist(mapping["truth"], moved["truth"]) < .005
        for step in range(6):
            send("drive", velocity=[0., .24, 0.], gait="walk", down=False)
            until("mapping", lambda f: f["travel"] > mapping["travel"] + (step+1)*.08)
        send("pause")
        stopped = until("mapping", lambda f: f["speed"] < .001)
        send("save_map")
        saved = until("ready")
        assert saved["localized"] and math.dist(saved["truth"], stopped["truth"]) < .005
        check_pose(saved, mapping)
        assert json.loads((work / "survey.json").read_text())["draft"]
        assert saved["frame"] > mapping["frame"] > moved["frame"]
        send("rebuild")
        send("pause")
        paused = until("mapping", lambda f: f["autoSurvey"] and f["surveyPaused"] and f["maps"])
        assert math.dist(paused["truth"], stopped["truth"]) < .005 and not paused["localized"]
        send("resume")
        until("mapping", lambda f: f["travel"] > paused["travel"] + .3)
        send("save_map")
        result = until("ready")
        assert result["localized"] and result["travel"] > paused["travel"] + .3
        check_pose(result, paused)

    check_occupancy(work)
    path, cloud, manifest = work/"room.yaml", work/"fastlio.pcd", work/"survey.json"
    digest = result["id"]
    info = json.loads(manifest.read_text())
    assert info["algorithm"] == "FAST-LIO2" and info["id"] == digest
    assert path.read_text().startswith("# fastlio.pcd sha256="+hashlib.sha256(cloud.read_bytes()).hexdigest()+"\n")
    with mission(work, "--no-prior") as (send, until):
        blank = until("unmapped")
        assert "id" not in blank and blank["tf"] is None and not blank["localized"]
        send("load_map", id="bad")
        until("unmapped", lambda f: f.get("switchRejected") and f["note"])
        send("load_map", id=digest)
        loaded = until("ready")
        assert loaded["localized"] and loaded["id"] == digest and loaded["travel"] == 0
    check_occupancy(work)

    with mission(work) as (send, until):
        loaded = until("ready")
        assert loaded["id"] == digest and loaded["travel"] == 0 and loaded["localized"]
        send("survey")
        until("mapping", lambda f: f["manualMapping"])
    # Closing a new survey without completion must leave the previous files intact.
    assert json.loads(manifest.read_text())["id"] == digest
    manifest.write_text(json.dumps(dict(info, scene="stale")))
    with mission(work) as (_, until):
        stale = until("unmapped")
        assert not stale["localized"] and "map" not in stale and not stale["autoSurvey"]

    # Even with a valid scene and raster hash, a raster alone is not navigable.
    raster = work/"raster"
    raster.mkdir()
    yaml = path.read_bytes().split(b"\n", 1)[1]
    pgm = (work/"room.pgm").read_bytes()
    raster_id = hashlib.sha256(yaml+pgm).hexdigest()
    (raster/"room.yaml").write_bytes(yaml)
    (raster/"room.pgm").write_bytes(pgm)
    (raster/"survey.json").write_text(json.dumps(dict(scene=info["scene"], id=raster_id)))
    with mission(raster) as (send, until):
        until("unmapped")
        send("load_map", id=raster_id)
        refused = until("unmapped", lambda f: f.get("switchRejected"))
        assert not refused["localized"] and not refused["registrations"] and "id" not in refused


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        check(Path(folder))
    print("PASS unmapped start, manual and automatic survey, stationary reuse and map selection")
