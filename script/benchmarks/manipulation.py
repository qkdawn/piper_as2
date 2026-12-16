"""Headless physical trials. Navigation runs are imported from check_manipulation.py."""

import argparse
import csv
import html
import json
from pathlib import Path
import sys
import subprocess
import shutil
import numpy as np
import mujoco as mj

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "web"))
from simulation.mobile import Mobile, quaternion, PERIOD

# Frozen before batch trials. SI units. Tracking tolerances below pad half-length
# for static servo, moving tolerance allows 0.05 m/s x 0.4 s servo lag.
POSITION = 0.010
ANGLE = 0.06
DYNAMIC = 0.020
RELEASE = 0.020
TARGETS = {
    1: (0.46, 0.04, 0.52),
    3: (0.49, 0.07, 0.50),
    4: (1.03, 0, 0.53),
    5: (0.48, 0.68, 0.52),
    6: (0.48, -0.68, 0.52),
    7: (0.9, 0.53, 0.53),
    8: (0.44, 0, 0.58),
    11: (0.21, 0, 0.36),
    12: (0.9, 0, 0.54),
    18: (0.92, 0, 0.54),
    19: (0.42, 0, 2.0),
}


def trial(sim, n, seed, variant, path):
    sim.reset()
    d, ik = sim.data, sim.ik
    rng = np.random.default_rng(seed)
    target = np.array(TARGETS.get(n, sim.ee)) + rng.uniform(-0.001, 0.001, 3)
    rot = sim.down.copy()
    if n == 2:
        mj.mju_mulQuat(rot, sim.down, np.array([np.cos(0.1), 0.0, 0.0, np.sin(0.1)]))
    if n in (9, 10):
        # FK goal on an independent scratch configuration, never the physical state.
        scratch = mj.MjData(sim.model)
        scratch.qpos[:] = d.qpos
        scratch.qpos[ik.pos[4]] = 1.205 if n == 9 else 0.015
        mj.mj_forward(sim.model, scratch)
        target = scratch.site("end_effector").xpos.copy()
        rot = quaternion(scratch.site("end_effector").xmat)
    auto = n in (14, 15, 16)
    mode = "ARM_ONLY" if n in (1, 2, 9, 10, 11) or variant == "A" else "WHOLE_BODY"
    if auto:
        sim.command(dict(mode="AUTO", target=sim.obj + rng.uniform(-0.001, 0.001, 3)))
        sim.task.fixed = variant == "A"
    else:
        cmd = dict(mode=mode, target=target)
        if n != 1:
            cmd.update(quat=rot)
        sim.command(cmd)
    history = []
    contacts = 0
    last = set()
    lifted = False
    dropped = False
    stopped = False
    stable = 0
    for i in range(1100 if auto else 400):
        if n == 13:
            sim.target = target + [0, 0.065 * np.sin(0.8 * d.time), 0.018 * np.sin(0.9 * d.time)]
        sim.step(10)
        phase = sim.task.phase if auto else sim.mode
        if n == 19 and sim.mode == "RECOVERY" and not stopped:
            stopped = bool(np.all(ik.u == 0))
            sim.command(dict(mode=mode, target=[0.47, 0.03, 0.52], quat=rot))
            continue
        lifted |= bool(sim.grip() and sim.obj[2] > 0.54)
        dropped |= bool(lifted and phase == "transport" and not sim.grip() and sim.obj[2] < 0.51)
        current = set()
        for c in d.contact:
            names = {sim.model.geom(g).name for g in c.geom}
            if "block" in names and names.intersection(
                {"pickup", "destination", "left_pad", "right_pad"}
            ):
                continue
            current.add(tuple(map(int, c.geom)))
        contacts += len(current - last)
        last = current
        err = np.linalg.norm(sim.target - sim.ee)
        angle = 2 * np.arccos(np.clip(abs(quaternion(d.site("end_effector").xmat) @ sim.quat), 0, 1))
        q = d.qpos[ik.pos]
        margin = np.min(np.minimum(q - ik.ranges[:, 0], ik.ranges[:, 1] - q))
        history.append(
            dict(
                t=d.time,
                phase=phase,
                q=q.tolist(),
                base=d.qpos[:3].tolist(),
                u=ik.u.tolist(),
                tcp=sim.ee.tolist(),
                object=sim.obj.tolist(),
                target=sim.target.tolist(),
                position_m=err,
                rotation_rad=angle,
                margin_rad=margin,
                clearance_m=ik.clearance,
                manipulability=ik.manipulability,
                qp_ms=ik.ms,
                grip=sim.grip(),
            )
        )
        stable = (
            stable + 1
            if err < POSITION and (n == 1 or angle < ANGLE) and np.linalg.norm(d.qvel[:3]) < 0.02
            else 0
        )
        if sim.error or (auto and phase == "done") or (not auto and n != 13 and stable >= 15):
            break

    def series(key):
        return np.array([p[key] for p in history])

    base = series("base")
    delta = np.diff(base, axis=0)
    yaw = base[:-1, 2]
    times = series("qp_ms")
    place = np.linalg.norm(sim.obj - sim.place)
    reason = sim.error
    success = stable >= 15
    if auto:
        success = lifted and not dropped and phase == "done" and place < RELEASE
    if n in (11, 12):
        success = np.linalg.norm(ik.u) < 0.05 and err > POSITION and min(series("clearance_m")) > 0.001
    if n == 13:
        success = np.max(series("position_m")[50:], initial=0) < DYNAMIC and len(history) == 400
    if n == 19:
        success = success and stopped
    if n in (5, 6):
        success = success and abs(base[-1, 1]) > 0.1
    if n == 3:
        success = success and np.linalg.norm(base[-1, :2]) < 0.02
    success = bool(success and not contacts and not reason)
    if contacts:
        reason = reason or "非预期接触"
    if not success:
        reason = reason or "未达到场景阈值"
    result = dict(
        case=f"T{n:02}",
        variant=variant,
        seed=seed,
        success=success,
        failure=reason,
        elapsed=d.time,
        position_m=err,
        rotation_rad=angle,
        travel=np.linalg.norm(delta[:, :2], axis=1).sum(),
        yaw_rad=abs(delta[:, 2]).sum(),
        lateral_m=abs(-np.sin(yaw) * delta[:, 0] + np.cos(yaw) * delta[:, 1]).sum(),
        arm_motion_rad=abs(np.diff(series("q"), axis=0)).sum(),
        min_margin_rad=min(series("margin_rad")),
        min_clearance_m=min(series("clearance_m")),
        min_manipulability=min(series("manipulability")),
        contacts=contacts,
        tcp_accel_rms=float(np.sqrt(np.mean(np.diff(series("tcp"), n=2, axis=0) ** 2)) / PERIOD**2)
        if len(history) > 2
        else None,
        qp_mean_ms=times.mean(),
        qp_p95_ms=np.percentile(times, 95),
        qp_p99_ms=np.percentile(times, 99),
        timeout_rate=float(np.mean(times > 1000 * PERIOD)),
        grasped=lifted if auto else None,
        dropped=dropped if lifted else None,
        place_error=place if auto else None,
    )
    (path / f"T{n:02}-{variant}-{seed}.json").write_text(
        json.dumps(dict(result=result, history=history)), encoding="utf8"
    )
    print(
        result["case"],
        variant,
        seed,
        success,
        reason,
        round(err, 4),
        round(angle, 4),
        contacts,
        flush=True,
    )


def report(out):
    rows = [
        json.loads(p.read_text(encoding="utf8"))["result"]
        for p in sorted((out / "traces").glob("T*.json"))
    ]
    for p in sorted((out / "nav").glob("?.json")):
        trial = json.loads(p.read_text(encoding="utf8"))
        row = trial["result"]
        row["case"] = "T20"
        frames = trial["history"]
        # T17 is the carried leg of the same run. Count each trial only once.
        carrying = [x for x in frames if x["phase"] == "nav_place"]
        if carrying:
            row["T17_success"] = bool(
                row["success"]
                and row["place_error"] < RELEASE
                and not row["dropped"]
                and row["contacts"] == 0
                and np.linalg.norm(np.subtract(carrying[-1]["base"][:2], carrying[0]["base"][:2])) > 0.5
            )
            row["T17_seconds"] = frames[-1]["t"] - carrying[0]["t"]
        poses = np.array([x["tcp"] for x in frames])
        if len(poses) > 2:
            dt = float(np.median(np.diff([x["t"] for x in frames])))
            row["tcp_accel_rms"] = float(np.sqrt(np.mean(np.diff(poses, n=2, axis=0) ** 2)) / dt**2)
        row["min_manipulability"] = min(
            (x["manipulability"] for x in frames if x["qp_ms"] > 0), default=None
        )
        rows.append(row)
    (out / "results.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf8")
    with (out / "results.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
        writer.writeheader()
        writer.writerows(rows)
    page = """<!doctype html><meta charset=utf-8><title>AS2 × PiPER</title>
<style>body{font:15px system-ui;background:#f5f7fa;color:#182d41;margin:4vw}table{border-collapse:collapse;width:100%;background:white}
td,th{padding:10px;border-bottom:1px solid #dae2eb;text-align:left}meter{width:90px}p{line-height:1.7}</style>
<h1>AS2 × PiPER &nbsp; / &nbsp; MuJoCo 实测</h1>
<p>A 固定底盘　B Nav2 到位后固定底盘　C 联合控制。仅 T20 对比三组导航任务。T17 的跨区放置取自 T20 的第二段，不单独计次。<br>
已知物体坐标，双指接触搬运。平面底盘约束高度与倾角。T11、T12 以无碰撞停在障碍外为通过条件。误差列在 T20 使用物体落点，其余为末端相对最终指令。</p>"""
    nav = [r for r in rows if r["case"] == "T20"]
    if nav:
        page += "<h2>任务分段</h2><table><tr><th>组别<th>抓起<th>T17 跨区放置<th>掉落<th>任务秒数（不含定位）<th>横移 m<th>累计关节运动 rad"
        for r in nav:

            def mark(key):
                return "—" if key not in r else "是" if r[key] else "否"

            page += f"""<tr><td>{r["variant"]}<td>{mark("grasped")}<td>{mark("T17_success")}<td>{mark("dropped") if r["grasped"] else "—"}<td>{r.get("task_s") or 0:.2f}<td>{r["lateral_m"]:.3f}<td>{r["arm_motion_rad"]:.3f}"""
        page += "</table><p>每组一次，无法据此判断哪种方法总体更优。下表耗时包括定位。A 未抓起，误差为原物体与放置点的距离。</p>"
    for case in ("T20", "local"):
        subset = [r for r in rows if (r["case"] == "T20") == (case == "T20")]
        if not subset:
            continue
        page += "<h2>" + ("跨区导航与抓放" if case == "T20" else "局部操作") + "</h2>"
        for v in "ABC":
            sample = [r for r in subset if r["variant"] == v]
            if sample:
                count = sum(bool(r["success"]) for r in sample)
                page += f'<p>{v}　<meter value="{count}" max="{len(sample)}"></meter>　{count} / {len(sample)} 通过</p>'
        page += (
            "<table><tr><th>场景 / 组 / 种子<th>结果<th>误差 mm<th>行程 m<th>耗时 s<th>QP P99 ms<th>诊断"
        )
        for r in subset:
            val = r.get("position_m", r.get("place_error"))
            color = "#11735b" if r["success"] else "#b43b29"
            page += f"""<tr><td>{r["case"]} / {r["variant"]} / {r.get("seed", "—")}<td style="color:{color}">{"通过" if r["success"] else "失败"}
<td>{val * 1000:.2f}<td>{r["travel"]:.3f}<td>{r["elapsed"]:.2f}<td>{r.get("qp_p99_ms") or 0:.2f}<td>{html.escape(r.get("failure") or "")}"""
        page += "</table>"
    (out / "report.html").write_text(page, encoding="utf8")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    p.add_argument("--seeds", type=int, nargs="+", default=[7, 23])
    p.add_argument(
        "--cases", choices=[*range(1, 17), 18, 19], type=int, nargs="+", default=[*range(1, 17), 18, 19]
    )
    p.add_argument("--variants", nargs="+", choices=["A", "C"], default=["C"])
    p.add_argument("--ros-map", help="WSL arena map path for A/B/C (domain 75)")
    p.add_argument("--report", action="store_true")
    args = p.parse_args()
    path = args.out / "traces"
    path.mkdir(parents=True, exist_ok=True)
    if not args.report:
        common = Mobile(pick=(2.0, 2.0, 0.49), place=(2.0, 2.5, 0.49))
        for n in args.cases:
            sim = common
            if n in (14, 15, 16):
                sim = Mobile(width={14: 0.036, 15: 0.046, 16: 0.03}[n])
            if n == 12:
                sim = Mobile(
                    '<geom type="box" size=".03 .35 .4" pos=".75 0 .55"/>',
                    pick=(2.0, 2.0, 0.49),
                    place=(2.0, 2.5, 0.49),
                )
            if n == 18:
                sim = Mobile(
                    "".join(
                        f'<geom type="box" size="1 .03 .5" pos=".6 {y} .5"/>' for y in [-0.33, 0.33]
                    ),
                    pick=(2.0, 2.0, 0.49),
                    place=(2.0, 2.5, 0.49),
                )
            for seed in args.seeds:
                for variant in args.variants:
                    trial(sim, n, seed, variant, path)
    if args.ros_map:
        from runtime_config import ROS_DISTRO, ROOT

        nav = args.out / "nav"
        nav.mkdir(exist_ok=True)
        for variant in "ABC":
            source = ROOT / f".cache/ros-lab/lyrical/runtime/manipulation/{variant}.json"
            before = source.stat().st_mtime_ns if source.exists() else None
            run = subprocess.run(
                [
                    "wsl.exe",
                    "-d",
                    ROS_DISTRO,
                    "--exec",
                    "bash",
                    "ros2_ws/run-offline.sh",
                    "check-manipulation",
                    variant,
                    "--map",
                    args.ros_map,
                ],
                cwd=ROOT,
            )
            if not source.exists() or source.stat().st_mtime_ns == before:
                raise RuntimeError(f"{variant}: missing fresh ROS result ({run.returncode})")
            shutil.copyfile(source, nav / source.name)
    report(args.out)
