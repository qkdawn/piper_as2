"""Capture the running simulator without writing its physical state.

Requires ffmpeg with libass. Output includes every 20 ms control sample as CSV.
"""
import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import mujoco as mj
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "web"))
from robot_state import JOINTS
from simulation.mobile import Mobile, PERIOD

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))
from manipulation import FootSupport, FOOT_ORDER

FPS = 25
LABEL = dict(nav_pick='导航至取件区', nav_place='带载导航', idle='定位', approach="接近", descend="下降", closing="夹紧", lift="抬升", transport="横移搬运",
             lower="放置", release="松爪", retreat="撤离", done="完成", ARM_ONLY="远目标跟踪",
             RECOVERY="恢复保护", IDLE="待机")
HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: 1280
PlayResY: 720
[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: title,Microsoft YaHei,31,&H00FFFFFF,&H00000000,&H00251F16,&H00251F16,-1,0,0,0,100,100,0,0,1,0,0,7,40,40,27,1
Style: phase,Microsoft YaHei,29,&H00DCED6B,&H00000000,&H00251F16,&H00251F16,-1,0,0,0,100,100,0,0,1,0,0,9,40,40,28,1
Style: stats,Microsoft YaHei,24,&H00F2EDE3,&H00000000,&H00251F16,&H00251F16,0,0,0,0,100,100,0,0,1,0,0,1,40,40,28,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def stamp(frame):
    return "0:%02d:%02d.%02d" % (frame//(60*FPS), frame//FPS % 60, frame*100//FPS % 100)


def gait_caption(state):
    legs = " ".join(leg for leg, touch in zip(FOOT_ORDER, state["foot_contact"]) if touch)
    tilt = np.arccos(np.clip(np.cos(state["rpy"][0]) * np.cos(state["rpy"][1]), -1, 1))
    return f"    倾角 {np.degrees(tilt):.1f}°    支撑 {legs or '无'}    净空 {max(state['foot_clearance_m'])*1000:.0f} mm"


def record(sim, folder, fixed):
    sim.reset()
    sim.command(dict(mode="ARM_ONLY", target=[1., 0., .60], quat=sim.down.tolist())
                if fixed else dict(mode="AUTO"))
    name = "arm-only-unreachable" if fixed else "whole-body-transfer"
    title = "固定底盘 · 远目标" if fixed else "全身协同 · 桌面搬运"
    feet = FootSupport(sim.model) if sim.walking else None
    if feet:
        name = "walking-" + name
        title = "四足站立 · 远目标" if fixed else "四足行走 · 桌面搬运"
    frames = []
    samples = []
    speed = 4 if fixed else 1
    step = round(PERIOD/sim.dt)
    for i in range(round(45/PERIOD)):
        sim.step(step)
        d = sim.data
        phase = sim.task.phase if sim.task else sim.mode
        err = np.linalg.norm(sim.target - sim.ee)
        yaw = d.qpos[2]
        walking = ()
        caption = ""
        if feet:
            state = feet.sample(d)
            roll, pitch, yaw = state["rpy"]
            walking = (state["height"], roll, pitch, state["support"], *state["foot_contact"],
                       *state["foot_clearance_m"], *d.qpos[sim.legs])
            caption = gait_caption(state)
        samples.append((d.time, phase, *d.qpos[:2], yaw, *d.qpos[sim.ik.pos], *sim.ee, *sim.target,
                        *sim.obj, sim.grip(), err, sim.error, *walking))
        terminal = sim.mode in ("RECOVERY", "IDLE")
        if i % round(speed/(FPS*PERIOD)) == 0 or terminal:
            # Store only rendering inputs. Replay happens on a private data object.
            frames.append((d.time, d.qpos.copy(), phase, sim.target.copy(), err, sim.obj[2],
                           sim.grip(), sim.error, caption))
        if terminal:
            break
    with (folder / (name+".csv")).open("w", encoding="utf-8-sig", newline="") as f:
        output = csv.writer(f)
        fields = "time_s phase x_m y_m yaw_rad q1 q2 q3 q4 q5 q6 ee_x ee_y ee_z target_x target_y target_z object_x object_y object_z bilateral_contact error_m failure".split()
        if feet:
            fields += ["height_m", "roll_rad", "pitch_rad", "support"]
            fields += [leg+"_contact" for leg in FOOT_ORDER]
            fields += [leg+"_clearance_m" for leg in FOOT_ORDER]
            fields += JOINTS
        output.writerow(fields)
        output.writerows(samples)
    print(name, phase, sim.error, d.time, err, flush=True)
    render(sim.model, folder / (name+".mp4"), frames, title, speed, fixed)
    return (phase == "RECOVERY" and "超时" in sim.error and err > .05 if fixed
            else phase == "done" and np.linalg.norm(sim.place-sim.obj) < .02)


def render(model, path, frames, title, speed, fixed, navigation=False):
    camera = mj.MjvCamera()
    camera.lookat[:] = [.38, .12, .415]
    camera.distance, camera.azimuth, camera.elevation = 1.68, 136, -24
    if navigation:
        camera.lookat[:] = [.18,.86,.4]
        camera.distance,camera.azimuth,camera.elevation = 2.4,155,-39
    options = mj.MjvOption()
    options.geomgroup[3] = 0  # Visual meshes in the replay, contact geometry stays in physics.
    model.vis.global_.offwidth, model.vis.global_.offheight = 1280, 720
    model.vis.headlight.ambient[:] = .52
    model.vis.headlight.diffuse[:] = .62
    model.vis.headlight.specular[:] = .07
    model.geom("floor").rgba[:] = [.145, .19, .24, 1.]
    replay = mj.MjData(model)
    subtitles = [HEADER]

    def line(start, end, style, text):
        subtitles.append(f"Dialogue: 0,{stamp(start)},{stamp(end)},{style},,0,0,0,,{text}\n")

    line(0, len(frames)+FPS, "title", f"AS2 × PiPER    /    {title}")
    with TemporaryDirectory() as temp, mj.Renderer(model, 720, 1280) as renderer:
        for i, (t, _, phase, _, error, z, contact, failure, caption) in enumerate(frames):
            end = i + 1 + (FPS if i == len(frames)-1 else 0)
            line(i, end, "phase", failure or LABEL.get(phase, phase))
            measurement = f"末端位置误差   {error*1000:.1f} mm" if fixed else (
                f"物体高度   {z*1000:.0f} mm       双指接触   {'是' if contact else '否'}")
            line(i, end, "stats", f"MuJoCo     {speed}×        仿真时间   {t:.2f} s          {measurement}{caption}")
        Path(temp, "info.ass").write_text("".join(subtitles), encoding="utf8")
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
               "-s", "1280x720", "-r", str(FPS), "-i", "-", "-vf", "ass=info.ass",
               "-c:v", "libx264", "-crf", "17", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
               str(path.resolve())]
        with subprocess.Popen(cmd, stdin=subprocess.PIPE, cwd=temp) as process:
            for _, positions, _, target, *_ in frames:
                replay.qpos[:] = positions
                mj.mj_forward(model, replay)
                renderer.update_scene(replay, camera=camera, scene_option=options)
                if fixed:
                    scene = renderer.scene
                    mj.mjv_initGeom(scene.geoms[scene.ngeom], mj.mjtGeom.mjGEOM_SPHERE,
                                    np.full(3, .02), target, np.eye(3).ravel(),
                                    np.array([.3, 1., .8, .9], dtype=np.float32))
                    scene.ngeom += 1
                pixels = renderer.render().tobytes()
                process.stdin.write(pixels)
            for _ in range(FPS):
                process.stdin.write(pixels)
            process.stdin.close()
            if process.wait():
                raise RuntimeError("ffmpeg failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--navigation",type=Path,help="C.json from check_manipulation")
    parser.add_argument("--walking", action="store_true", help="Record articulated gait and actual foot contacts")
    args = parser.parse_args()
    args.folder.mkdir(exist_ok=True, parents=True)
    if args.navigation:
        sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"ros2_ws/src/as2_localization"))
        from as2_localization.arena_scene import WALLS,boxes
        log=json.loads(args.navigation.read_text(encoding="utf8"))
        if bool(log["result"].get("walking")) != args.walking:
            parser.error("日志与 --walking 的基座类型不一致")
        sim=Mobile(walking=args.walking,worldbody_extra=boxes(WALLS),pick=(.55,.8,.46),place=(.55,1.65,.46))
        history=log["history"]
        if len(history) < 2:
            parser.error("导航轨迹至少需要两帧")
        FPS=round(1/(history[1]["t"]-history[0]["t"]))
        frames=[(x["t"],x["qpos"],x["phase"],None,None,x["object"][2],x["grip"],"",gait_caption(x) if args.walking else "") for x in history]
        render(sim.model,args.folder/("walking-navigation.mp4" if args.walking else "navigation.mp4"),frames,"FAST-LIO2 + Nav2  /  "+log["result"]["variant"],1,False,True)
        raise SystemExit
    simulator = Mobile(walking=args.walking)
    if not all([record(simulator, args.folder, fixed) for fixed in (False, True)]):
        raise SystemExit("Unexpected outcome. Inspect recorded failures.")
