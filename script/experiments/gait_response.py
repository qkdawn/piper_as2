"""Offline stress test of workbench joint references on the unrestrained AS2 MJCF."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys

import mujoco as mj
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "web"), str(ROOT / "ros2_ws/src/as2_localization")]
from as2_localization.as2 import SWEEP_RADIUS
from as2_localization.mines import Terrain
from simulation.physics import REV, load_model

SCENES = ["flat", "rough", "minexplore", "persephone", "niosh-sr"]
TWISTS = {"stand": [0, 0, 0], "forward": [.25, 0, 0], "reverse": [-.25, 0, 0],
          "left": [0, .2, 0], "right": [0, -.2, 0], "turn": [0, 0, .8], "combined": [.2, .15, .6]}
SETTLE, DURATION = 1., 2.


def references(gait, dt):
    # Run the same phase integrator and IK at every simulation step.
    script = """
    import {sample, posture} from './frontend/src/renderers/gait.js'
    const [gait, dt, steps, twists] = JSON.parse(process.argv[1])
    const out = {}
    for(const [name, velocity] of Object.entries(twists)) {
      let previous
      out[name] = Array.from({length: steps}, (_, i) => {
        const frame = {truth:[0,0,0], velocity, gait, t:i*dt}
        sample(frame, previous)
        previous = frame
        return posture(frame).joints
      })
    }
    console.log(JSON.stringify(out))
    """
    args = [gait, dt, round(DURATION/dt), TWISTS]
    return json.loads(subprocess.check_output(
        ["node", "--input-type=module", "-e", script, json.dumps(args)], cwd=ROOT))


def rubble(seed):
    # Loose angular proxies on both sides of each initial stance, clear of the standing feet.
    rng = np.random.default_rng(seed)
    return np.array([(i*x, j*y, rng.uniform(0., math.tau)) for i in (-1, 1) for j in (-1, 1)
                     for x, y in [(.34, .15), (.41, .15), (.27, .24), (.20, .24), (.11, .15)]])


def ground(scene, seed):
    if scene == "rubble":
        return None, hashlib.sha256(rubble(seed).tobytes()).hexdigest()
    if scene == "flat":
        return None, "plane"
    if scene == "rough":
        # Fixed roughness only. Loose stones and friction variation are excluded.
        h = np.random.default_rng(seed).uniform(0., .025, (61, 61))
        return (h, .04), hashlib.sha256(h.tobytes()).hexdigest()
    terrain = Terrain(scene)
    floor, _ = terrain.patch((0., 0.), math.ceil(1.2/terrain.res))
    return (floor, terrain.res), terrain.version


def half_response(twists, reference, dt):
    """First trailing 100 ms mean to reach half the signed axis command."""
    window = round(.1/dt)
    result = []
    for axis, ref in enumerate(reference):
        if not ref or len(twists) < window:
            result.append(None)
            continue
        avg = np.convolve(twists[:, axis], np.ones(window)/window, mode="valid")
        hits = np.flatnonzero(avg/ref >= .5)
        result.append(float((hits[0]+window-1)*dt) if len(hits) else None)
    return result


def simulate(model, floor, targets, reference):
    data = mj.MjData(model)
    dt = model.opt.timestep
    joints = model.actuator_trnid[:, 0]
    qi, vi = model.jnt_qposadr[joints], model.jnt_dofadr[joints]
    initial = np.array([0., .75, -1.5]*4)
    data.qpos[qi] = initial
    data.qpos[2] = .39 + (floor[0].max() if floor else 0.)
    extent = floor[1]*(len(floor[0])//2) if floor else math.inf
    ground_id = model.geom("floor").id
    stones = {b for b in range(model.nbody) if model.body(b).name.startswith("stone")}
    terrain = {ground_id} | {g for g, b in enumerate(model.geom_bodyid) if b in stones}
    stone_steps = 0
    impact = None
    other_jac = np.empty((3, model.nv))
    feet = np.flatnonzero((model.geom_type == mj.mjtGeom.mjGEOM_SPHERE) &
                          np.isclose(model.geom_size[:, 0], .028))
    if len(feet) != 4 or not model.actuator_ctrllimited.all():
        raise ValueError("Unexpected AS2 foot geometry or actuator limits")
    foot_travel = {int(g): 0. for g in feet}
    jac = np.empty((3, model.nv))
    trace = []
    peak_tilt = saturated = 0
    velocities = np.empty((len(targets), 3))
    max_foot_radius = 0.
    support_steps = np.zeros(5, dtype=int)
    status = "elapsed"
    warmup = round(SETTLE/dt)
    for i in range(-warmup, len(targets)):
        # Same posture PD gains as check-mine-physics.py. No root forces or pose corrections.
        target = initial if i < 0 else targets[i]
        data.ctrl[:] = 180*(target-data.qpos[qi]) - 5*data.qvel[vi]
        velocity = data.qvel.copy()
        mj.mj_step(model, data)
        if data.warning.number.any() or not np.isfinite(data.qpos).all():
            raise RuntimeError("MuJoCo integration warning")
        support = set()
        on_stone = False
        for c in data.contact:
            if (c.geom1 in terrain) == (c.geom2 in terrain):
                continue
            surface, geom = (c.geom1, c.geom2) if c.geom1 in terrain else (c.geom2, c.geom1)
            on_stone |= surface != ground_id
            if geom not in foot_travel:
                status = "nonfoot_contact"
                if impact is None:
                    impact = dict(body=model.body(model.geom_bodyid[geom]).name,
                                  surface="floor" if surface == ground_id else model.body(model.geom_bodyid[surface]).name,
                                  time=i*dt)
            elif geom not in support:
                support.add(geom)
                if i >= 0:
                    mj.mj_jac(model, data, jac, None, c.pos, model.geom_bodyid[geom])
                    if surface != ground_id:
                        mj.mj_jac(model, data, other_jac, None, c.pos, model.geom_bodyid[surface])
                        jac -= other_jac
                    tangent = c.frame.reshape(3, 3)[1:] @ (jac @ velocity)
                    foot_travel[geom] += float(np.linalg.norm(tangent)*dt)
        tilt = math.degrees(math.acos(np.clip(1-2*(data.qpos[4]**2+data.qpos[5]**2), -1., 1.)))
        if np.max(np.abs(data.qpos[:2])) + SWEEP_RADIUS >= extent:
            status = "patch_boundary"
        if i < 0:
            if status != "elapsed" or (i == -1 and len(support) != 4):
                raise RuntimeError("Unstable initial support")
            continue
        stone_steps += int(on_stone)
        peak_tilt = max(peak_tilt, tilt)
        support_steps[len(support)] += 1
        saturated += int(np.any(np.abs(data.ctrl) > model.actuator_ctrlrange[:, 1]))
        # Free-joint translation is in world axes and angular rate in body axes.
        local = data.xmat[model.jnt_bodyid[0]].reshape(3, 3).T @ velocity[:3]
        twist = np.array([local[0], local[1], velocity[5]])
        velocities[i] = twist
        # Root and geom frames here both correspond to the pre-step configuration.
        xy = data.geom_xpos[feet, :2] - data.xpos[model.jnt_bodyid[0], :2]
        max_foot_radius = max(max_foot_radius, float(np.max(
            np.linalg.norm(xy, axis=1) + model.geom_size[feet, 0])))
        if i % 10 == 0 or status != "elapsed" or i == len(targets)-1:
            trace.append(dict(t=(i+1)*dt, pose=data.qpos[:7].tolist(), tiltDeg=tilt,
                              preStepTwist=twist.tolist(), support=len(support)))
        if status != "elapsed":
            break
    duration = (i+1)*dt
    velocities = velocities[:i+1]
    mj.mj_forward(model, data)
    shifts = [float(np.linalg.norm(data.body(b).xpos-model.body_pos[b])) for b in sorted(stones)]
    return dict(impact=impact, stoneContactS=stone_steps*dt, finalStoneShiftM=shifts, status=status, duration=duration, meanTwist=velocities.mean(axis=0).tolist(),
                halfResponseS=half_response(velocities, reference, dt), maxFootRadiusM=max_foot_radius,
                peakTiltDeg=peak_tilt, saturationFraction=saturated/(i+1),
                supportSeconds=(support_steps*dt).tolist(),
                footTangentM={model.body(model.geom_bodyid[g]).name: d for g, d in foot_travel.items()},
                trace=trace)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenes", nargs="+", choices=[*SCENES, "rubble"], default=SCENES)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--gait", choices=["walk", "trot", "high"], default="trot")
    parser.add_argument("--output", type=Path, default=ROOT/".cache/gait-response")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    targets = None
    for key in args.scenes:
        floor, version = ground(key, args.seed)
        model = load_model(ground=floor, stones=rubble(args.seed) if key == "rubble" else ())
        if targets is None:
            targets = references(args.gait, model.opt.timestep)
        rows = {name: simulate(model, floor, np.asarray(commands), TWISTS[name]) for name, commands in targets.items()}
        result = dict(scene=key, sceneVersion=version, seed=args.seed, model=REV, mujoco=mj.__version__,
                      dt=model.opt.timestep, gait=args.gait, reference=TWISTS, trials=rows,
                      gaitSha256=hashlib.sha256((ROOT/"frontend/src/renderers/gait.js").read_bytes()).hexdigest())
        path = args.output/f"{key}-{args.gait}-{args.seed}.json"
        path.write_text(json.dumps(result, allow_nan=False), encoding="utf8")
        for name, row in rows.items():
            print(key, name, row["status"], row["duration"], np.round(row["meanTwist"], 3),
                  round(row["peakTiltDeg"], 2), round(max(row["footTangentM"].values()), 3))


if __name__ == "__main__":
    main()
