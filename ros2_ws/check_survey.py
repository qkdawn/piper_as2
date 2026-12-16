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


def check(work):
    with mission(work) as (send, until):
        initial = until("unmapped", lambda f: f["frame"] > 42)
        assert initial["travel"] == initial["speed"] == initial["amcl"] == initial["maps"] == 0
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
        assert math.dist(saved["pose"][:2], saved["truth"][:2]) < .2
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
        assert math.dist(result["pose"][:2], result["truth"][:2]) < .2

    check_occupancy(work)
    # Reproduce the original YAML threshold while keeping a valid map hash.
    path = work / "room.yaml"
    old_yaml = path.read_bytes().replace(b"free_thresh: 0.196", b"free_thresh: 0.25")
    path.write_bytes(old_yaml)
    manifest = work / "survey.json"
    legacy = hashlib.sha256(old_yaml + (work / "room.pgm").read_bytes()).hexdigest()
    assert legacy != result["id"]
    manifest.write_text(json.dumps(dict(json.loads(manifest.read_text()), id=legacy)))
    with mission(work, "--no-prior") as (send, until):
        blank = until("unmapped")
        assert "id" not in blank and blank["tf"] is None and not blank["localized"]
        send("load_map", id="bad")
        until("unmapped", lambda f: f.get("switchRejected") and f["note"])
        send("load_map", id=legacy)
        loaded = until("ready")
        assert loaded["localized"] and loaded["id"] == legacy and loaded["travel"] == 0
    check_occupancy(work)
    assert path.read_bytes() == old_yaml

    with mission(work) as (send, until):
        loaded = until("ready")
        assert loaded["id"] == legacy and loaded["travel"] == 0 and loaded["localized"]
        send("survey")
        until("mapping", lambda f: f["manualMapping"])
    # Closing a new survey without completion must leave the previous files intact.
    assert json.loads(manifest.read_text())["id"] == legacy
    manifest.write_text(json.dumps(dict(id=legacy, scene="stale")))
    with mission(work) as (_, until):
        stale = until("unmapped")
        assert not stale["localized"] and "map" not in stale and not stale["autoSurvey"]


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        check(Path(folder))
    print("PASS unmapped start, manual and automatic survey, stationary reuse and map selection")
