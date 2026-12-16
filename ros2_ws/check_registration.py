"""Independent first-scan registration trials. Run with the isolated nav-bench launcher."""
import argparse
from contextlib import closing
import json
import math
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import time

import mujoco
import numpy as np
import yaml

from bench_courses import Course
from as2_localization.experiment import revision
from as2_localization.lio_map import load_cloud
from as2_localization.lio_registration import Locator
from as2_localization.memory import WORKER
from as2_localization.mines import Terrain
from as2_localization.mission import Mission
from as2_localization.runtime import isolated_ros, services
from as2_localization.tracking import configure


class Captured(Exception):
    pass


def capture(source, folder, terrain, start):
    for name in ("room.yaml","room.pgm","survey.json","fastlio.pcd"):
        shutil.copyfile(source/name, folder/name)
    node = Mission("localization", folder, terrain)
    node.plant.d.qpos[:] = start
    mujoco.mj_forward(node.plant.model, node.plant.d)
    if node.plant.d.ncon:
        node.destroy_node()
        raise ValueError("Occupied start")
    cloud = []

    def intercept(xyz, flat):
        # Intercept before any locator, priors, controller or TF initialization.
        cloud.append(np.ascontiguousarray(xyz, dtype="<f4"))
        raise Captured()

    node.lio.register = intercept
    try:
        with services(node, folder, configure):
            raise RuntimeError("Failed to isolate the first LIO sample")
    except Captured:
        return cloud[0], node.plant.d.qpos.tolist()


def starts(folder, rng, count):
    meta = yaml.safe_load((folder/"room.yaml").read_text())
    res = meta["resolution"]
    h = (folder/"room.pgm").read_bytes().split(b"\n",3)
    w,m = map(int,h[1].split())
    free = np.frombuffer(h[-1],np.uint8).reshape(m,w)[::-1] == 254
    cells = np.argwhere(free)
    k = math.ceil(.55/res)
    yield "restart", [0.,0.,0.]
    transport = True
    for j,i in cells[rng.permutation(len(cells))]:
        p = (np.array([i+.5,j+.5])*res+meta["origin"][:2]).tolist()
        if (np.linalg.norm(p) >= 1.5 and k<=i<w-k and k<=j<m-k and
                free[j-k:j+k+1,i-k:i+k+1].all()):
            # A fresh plant and LIO process after the original location has
            # shut down model relocation while powered off, without a prior.
            if transport:
                yield "transport", [*p, rng.uniform(-math.pi,math.pi)]
                transport = False
                continue
            yield "cold", [*p, rng.uniform(-math.pi,math.pi)]
            count -= 1
            if not count:
                return
    raise ValueError("Insufficient free starts")


def official(db, scan):
    result = subprocess.run([str(WORKER.with_name("blind")),db,scan], check=True,
        env=dict(os.environ, LD_LIBRARY_PATH=""), capture_output=True, text=True, timeout=30)
    line = next(r for r in result.stdout.splitlines() if r.startswith("result "))
    _,seconds,loop,local,*pose = line.split()
    return dict(seconds=float(seconds), loop=int(loop), proximity=int(local),
                pose=list(map(float,pose)) if pose else None)


def compare(source, terrain, db, out, count):
    out.mkdir()
    rng = np.random.default_rng(321)
    points = load_cloud(source)
    shutil.copyfile(source/"fastlio.pcd",out/"fastlio.pcd")
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        clean = Path(tmp)/"blind.db"
        with closing(sqlite3.connect(db.as_uri()+"?mode=ro",uri=True)) as src:
            with closing(sqlite3.connect(clean)) as local:
                src.backup(local)
                local.execute("UPDATE Admin SET opt_last_localization=NULL")
                local.commit()
        for i,(group,start) in enumerate(starts(source,rng,count)):
            with tempfile.TemporaryDirectory(dir=tmp) as folder, isolated_ros():
                scan,truth = capture(source, Path(folder), terrain, start)
            path = out/f"{i}.xyz"
            scan.tofile(path)
            a = official(clean,path)
            t = time.monotonic()
            baseline = Locator(points).locate(scan)
            b = dict(seconds=time.monotonic()-t,pose=baseline)
            data = dict(group=group, official=a, baseline=b, truth=truth)
            (out/f"{i}.json").write_text(json.dumps(data,default=float))
            print(out.name, i, data, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("library",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("batches",nargs="+")
    parser.add_argument("--count",type=int,default=3)
    args = parser.parse_args()
    if os.environ.get("AS2_NAV_BENCH")!="1" or not args.library.is_absolute():
        parser.error("requires exclusive nav-bench isolation and absolute library path")
    os.environ.pop("AS2_MEMORY_DIR",None)
    args.output.mkdir()
    seen = set()
    for batch in args.batches:
        for folder in sorted(Path(batch).glob("[0-9][0-9][0-9]-*")):
            key = folder.name[4:]
            if key in seen or key not in ("T01","T09","minexplore","niosh-sr","persephone"):
                continue
            seen.add(key)
            terrain = None if key=="T01" else Course(key) if key=="T09" else Terrain(key)
            compare(folder, terrain, args.library/revision(folder)/"memory.db", args.output/key, args.count)
