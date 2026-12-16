"""Offline CAD parity and contact-only lift. No SDK sessions."""
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import mujoco as mj
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "web"))
from simulation import assets
from simulation.piper_model import CACHE, HOME, attach


@unittest.skipUnless(CACHE.is_dir(), "run python -m simulation.piper_model")
class PiperModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assets.verify()
        source = ET.parse(assets.CACHE / "as2.xml")
        source.find("compiler").set("meshdir", assets.CACHE.as_posix())
        cls.xml = attach(ET.tostring(source.getroot(), encoding="unicode"))

    def test_urdf_frames(self):
        # Independently load upstream URDF through MuJoCo's native parser.
        raw = (CACHE / "piper_description.urdf").read_text(encoding="utf8")
        urdf = ET.fromstring(raw.replace("package://piper_description/meshes/", CACHE.as_posix()+"/"))
        ET.SubElement(ET.SubElement(urdf, "mujoco"), "compiler", fusestatic="false")
        ref = mj.MjModel.from_xml_string(ET.tostring(urdf, encoding="unicode"))
        model = mj.MjModel.from_xml_string(self.xml)
        d, u = mj.MjData(model), mj.MjData(ref)
        self.assertEqual((model.nq, model.nv, model.nu), (27, 26, 20))
        d.qpos[7:19] = [0, .75, -1.5] * 4
        rng = np.random.default_rng(22)
        for _ in range(10):
            u.qpos[:] = rng.uniform(*ref.jnt_range.T)
            d.qpos[19:] = u.qpos
            d.qpos[-1] *= -1
            mj.mj_forward(ref, u)
            mj.mj_forward(model, d)
            for i, name in enumerate(["link1", "link2", "link3", "link4", "link5", "link6",
                                      "left_finger", "right_finger"], 1):
                link = u.body(f"link{i}")
                offset = d.body("piper_base_link").xpos
                np.testing.assert_allclose(d.body(name).xpos-offset, link.xpos, atol=1e-9)
                np.testing.assert_allclose(d.body(name).xmat, link.xmat, atol=1e-9)

    def test_grip_lift_release(self):
        root = ET.fromstring(self.xml)
        world = root.find("worldbody")
        base = world.find("body")
        ET.SubElement(ET.SubElement(root, "equality"), "weld", body1="base_link", solref=".005 1")
        base.set("pos", "0 0 .35")
        ET.SubElement(root, "option", integrator="implicitfast")
        ET.SubElement(world, "geom", type="box", size=".08 .08 .01", pos=".487 0 .478")
        box = ET.SubElement(world, "body", name="payload", pos=".487 0 .508")
        ET.SubElement(box, "freejoint")
        ET.SubElement(box, "geom", name="cube", type="box", size=".02 .02 .02", mass=".05")
        m = mj.MjModel.from_xml_string(ET.tostring(root, encoding="unicode"))
        d = mj.MjData(m)
        d.qpos[7:19] = [0, .75, -1.5] * 4
        d.qpos[19:27] = d.ctrl[12:] = [*HOME, .035, .035]
        mj.mj_forward(m, d)
        self.assertTrue(all(m.geom("cube").id in c.geom for c in d.contact))
        d.ctrl[-2:] = .017
        mj.mj_step(m, d, nstep=200)
        for delta in np.linspace(0, .2, 300):
            d.ctrl[13] = HOME[1] - delta
            d.ctrl[16] = HOME[4] + delta * .6
            mj.mj_step(m, d)
        mj.mj_step(m, d, nstep=300)
        self.assertGreater(d.body("payload").xpos[2], .558)
        contacts = {m.geom(i).name for c in d.contact for i in c.geom}
        self.assertTrue({"left_pad", "right_pad", "cube"} <= contacts)
        d.ctrl[-2:] = .035
        mj.mj_step(m, d, nstep=400)
        self.assertAlmostEqual(d.body("payload").xpos[2], .508, delta=.002)
        self.assertFalse(d.warning.number.any())
