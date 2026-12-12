"""Unactuated drop experiment in a Z-up plane, independent of the hardware SDK."""
import json
import xml.etree.ElementTree as ET
from time import perf_counter

import mujoco as mj
import numpy as np

from .assets import CACHE, MANIFEST, ROOT, REV, verify

JOINTS = tuple(f"{leg}_{part}_joint" for leg in ("FR", "FL", "RR", "RL")
               for part in ("hip", "thigh", "calf"))


def load_model(folder=CACHE):
    verify(folder)
    root = ET.parse(folder / "as2.xml").getroot()
    root.find("compiler").set("meshdir", ".")
    ET.SubElement(root.find("worldbody"), "geom", type="plane", name="floor", size="0 0 0.05")
    assets = {n: (folder / n).read_bytes() for n in MANIFEST["sha256"] if n.endswith(".STL")}
    model = mj.MjModel.from_xml_string(ET.tostring(root, encoding="unicode"), assets=assets)
    rig = json.loads((ROOT / "web/sensors/ui/as2/rig.json").read_text())
    if rig["revision"] != REV or (model.nu, model.nq, model.nv) != (12, 19, 18):
        raise ValueError("模型版本、自由度或电机数量不符")
    for i, name in enumerate(JOINTS):
        joint = model.joint(name)
        link = rig["links"][name.removesuffix("_joint")]
        if (model.actuator_trnid[i, 0] != joint.id or link["motor"] != i
                or not np.allclose(joint.axis, link["axis"])):
            raise ValueError(f"模型关节映射或轴方向不符：{name}")
    return model


class Drop:
    def __init__(self):
        self.model = load_model()
        self.data = mj.MjData(self.model)
        self.indices = [int(self.model.joint(name).qposadr[0]) for name in JOINTS]
        self.dt = float(self.model.opt.timestep)
        self.reset()

    def reset(self):
        mj.mj_resetData(self.model, self.data)
        # The XML defaults for the calves are outside their physical joint limits.
        self.data.qpos[self.indices] = [0, .75, -1.5] * 4
        self.data.qpos[2] = .65
        mj.mj_forward(self.model, self.data)
        self.frame = 0

    def step(self, count=1):
        if count <= 0:
            raise ValueError("step count must be positive")
        mj.mj_step(self.model, self.data, nstep=count)
        if np.any(self.data.warning.number) or not np.isfinite(self.data.qpos).all():
            raise RuntimeError("物理解算异常，已停止")
        self.frame += count

    def observe(self):
        q = self.data.qpos
        return dict(frame=self.frame, time=round(float(self.data.time), 9), step=self.dt,
                    source="mujoco", experiment="passive_drop", valid=True,
                    position_m=q[:3].tolist(), quaternion_wxyz=q[3:7].tolist(),
                    contacts=self.data.ncon,
                    joints_rad=dict(zip(JOINTS, q[self.indices].tolist())))


def check():
    sim = Drop()
    start = perf_counter()
    sim.step(5000)
    wall = perf_counter() - start
    return dict(revision=REV, engine=mj.__version__, elapsed=wall,
                rtf=sim.data.time / wall, state=sim.observe())
