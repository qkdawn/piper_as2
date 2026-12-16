"""Local AS2 standing contact test on the mine floor. No gait or navigation controller."""

import argparse
import json
import math
from pathlib import Path
import sys
import time

import mujoco as mj
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "web"), str(ROOT / "ros2_ws/src/as2_localization")]
from as2_localization.arena import Arena  # noqa: E402
from as2_localization.mines import Terrain  # noqa: E402
from simulation.physics import load_model  # noqa: E402


def check(key):
    start = time.perf_counter()
    terrain = Terrain(key)
    base = Arena(terrain)
    scans = base.scan()
    load_ms = (time.perf_counter() - start) * 1000
    if base.d.ncon or np.count_nonzero(scans < 15) < 5:
        raise RuntimeError("Invalid spawn or scan")
    # Local heightfield centred on the same sample as the map origin.
    floor, _ = terrain.patch((0.0, 0.0), math.ceil(0.55 / terrain.res))
    model = load_model(ground=(floor, terrain.res))
    data = mj.MjData(model)
    joints = model.actuator_trnid[:, 0]
    qi, vi = model.jnt_qposadr[joints], model.jnt_dofadr[joints]
    target = np.array([0.0, 0.75, -1.5] * 4)
    data.qpos[qi] = target
    data.qpos[2] = 0.39 + floor[len(floor) // 2, len(floor) // 2]
    floor_id = model.geom("floor").id
    feet = set(
        np.flatnonzero(
            (model.geom_type == mj.mjtGeom.mjGEOM_SPHERE) & np.isclose(model.geom_size[:, 0], 0.028)
        )
    )
    if len(feet) != 4:
        raise ValueError("Expected four original AS2 foot spheres")
    bad = 0
    peak_tilt = 0.
    first_support = None
    slip = {int(g): 0. for g in feet}
    jac = np.empty((3, model.nv))
    support = set()
    mj.mj_forward(model, data)
    for _ in range(round(3 / model.opt.timestep)):
        # Fixed posture in the offline XML model, with its native motor limits.
        data.ctrl[:] = 180 * (target - data.qpos[qi]) - 5 * data.qvel[vi]
        # mj_step reports contacts at the pre-integration configuration.
        velocity = data.qvel.copy()
        mj.mj_step(model, data)
        tilt = math.acos(np.clip(1.-2.*(data.qpos[4]**2 + data.qpos[5]**2), -1., 1.))
        peak_tilt = max(peak_tilt, tilt)
        support.clear()
        for contact in data.contact:
            if floor_id in contact.geom:
                g = contact.geom1 if contact.geom2 == floor_id else contact.geom2
                if g in feet:
                    if g not in support:
                        mj.mj_jac(model, data, jac, None, contact.pos, model.geom_bodyid[g])
                        tangent = contact.frame.reshape(3, 3)[1:] @ (jac @ velocity)
                        slip[int(g)] += np.linalg.norm(tangent)*model.opt.timestep
                        support.add(int(g))
                else:
                    bad += 1
        if first_support is None and len(support) == 4:
            first_support = data.time - model.opt.timestep
    z, slope = terrain.surface(data.qpos[:2])
    stable = (
        not data.warning.number.any()
        and len(support) == 4
        and bad == 0
        and data.qpos[2] - z > 0.22
        and data.qpos[3] ** 2 > 0.95
        and np.linalg.norm(data.qvel) < 0.1
    )
    result = dict(
        scene=key,
        version=terrain.version,
        model="AS2-12DOF",
        test="stationary_on_heightfield",
        base_load_scan_ms=round(load_ms, 1),
        min_scan_m=round(float(scans.min()), 3),
        floor_angle_deg=round(math.degrees(math.atan(math.hypot(*slope))), 2),
        time_s=round(data.time, 2),
        support=len(support),
        first_four_contacts_s=first_support,
        peak_tilt_deg=round(math.degrees(peak_tilt), 3),
        final_xy_drift_m=round(float(np.linalg.norm(data.qpos[:2])), 5),
        contact_tangent_m={model.body(model.geom_bodyid[g]).name: round(float(value), 5)
                           for g, value in slip.items()},
        nonfoot_floor_contacts=bad,
        z_above_floor_m=round(float(data.qpos[2]) - z, 4),
        stable=bool(stable),
    )
    path = ROOT / ".cache/sim-scenes/built" / key / "standing.json"
    path.write_text(json.dumps(result, indent=2), encoding="utf8")
    print(json.dumps(result), flush=True)
    return stable


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenes", nargs="*")
    args = parser.parse_args()
    keys = args.scenes or sorted(
        d.parent.name for d in (ROOT / ".cache/sim-scenes/built").glob("*/scene.json")
    )
    checks = [check(key) for key in keys]
    sys.exit(0 if checks and all(checks) else 1)
