import unittest
from pathlib import Path
import sys
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
from lab.quest import Quest


def sample(frame, **options):
    def controller():
        return dict(tracked=True, valid=True, pos=[0., 0., 0.], quat=[0., 0., 0., 1.],
                    stick=[0.,0.], stick_click=False, primary=False, secondary=False,
                    menu=False, squeeze=0., trigger=0.)
    packet = dict(frame=frame, mono=frame*.05, left=controller(), right=controller(),
                  head=controller(), space="local", state="FOCUSED")
    for key, value in options.items():
        if key in ("left", "right", "head"):
            packet[key].update(value)
        else:
            packet[key] = value
    return packet


class QuestTests(unittest.TestCase):
    def setUp(self):
        self.q = Quest()
        self.q.read(sample(1), .05)

    def read(self, frame, **options):
        return self.q.read(sample(frame, **options), frame*.05)

    def test_clutch_delta_rotation_gripper_and_reengage(self):
        self.read(2, right=dict(squeeze=1, pos=[2, 1, 0], trigger=.2))
        arm = self.q.arms["piper_1"]
        np.testing.assert_allclose(arm.xyz, [0]*3)
        self.assertEqual(arm.opening, 1)
        self.read(3, right=dict(squeeze=1, pos=[2, 1.1, -.2], trigger=.7,
                                quat=[0, .5, 0, .75**.5]))
        np.testing.assert_allclose(arm.xyz, [.2, 0, .1])
        np.testing.assert_allclose(arm.q, [0, 0, .5, .75**.5])
        self.assertAlmostEqual(arm.opening, .5)
        self.read(4)
        self.read(5, right=dict(squeeze=1, pos=[-2, 0, 0]))
        np.testing.assert_allclose(arm.xyz, [.2, 0, .1])
        with self.assertRaises(ValueError):
            self.read(6, right=dict(squeeze=1, pos=[-2, 1, 0]))

    def test_neutral_required_and_independent_tracking(self):
        self.assertEqual(self.read(2,left=dict(squeeze=1, stick=[0, 1])), [0]*3)
        self.read(3,left=dict(squeeze=1,trigger=1),right=dict(squeeze=1))
        v = self.read(4,left=dict(squeeze=1,stick=[0,1],trigger=1,pos=[0,.05,0]),
                      right=dict(squeeze=1,stick=[-1,1]))
        self.assertAlmostEqual(v[0], .8)
        self.assertEqual(v[2], 1.)
        self.assertAlmostEqual(self.q.body[0], .05)
        v = self.read(5,left=dict(squeeze=1,stick=[.01,.01]),right=dict(valid=False))
        self.assertEqual(v,[0]*3)
        self.assertEqual(self.q.state()["engaged"],["left"])
        v = self.read(6,left=dict(tracked=False),right=dict(squeeze=1))
        self.assertEqual(v,[0]*3)
        self.assertEqual(self.q.state()["engaged"],[])
        self.read(7)
        self.read(8,right=dict(squeeze=1))
        self.assertEqual(self.q.state()["engaged"],["right"])

    def test_focus_clock_space_and_untracked(self):
        for invalid in [dict(state="VISIBLE"),dict(space="stage"),dict(calib=1),
                        dict(head=dict(valid=False)),dict(left=dict(tracked=False),right=dict(valid=False)),
                        dict(left=dict(trigger=float("nan"))),dict(right=dict(quat=[0]*4))]:
            q = Quest()
            q.read(sample(1),.05)
            with self.assertRaises(ValueError):
                q.read(sample(2, **invalid),.1)
        with self.assertRaises(ValueError):
            self.read(1)
        with self.assertRaises(ValueError):
            self.q.read(sample(2), .9)

    def test_swapped_hands(self):
        self.q.base_hand = "right"
        self.read(2, right=dict(squeeze=1), left=dict(squeeze=1))
        v = self.read(3,right=dict(squeeze=1,stick=[0,1]),left=dict(squeeze=1,pos=[.1,0,0]))
        self.assertEqual(v,[.5,0,0])
        np.testing.assert_allclose(self.q.arms["piper_1"].xyz,[0,-.1,0])

    def test_focused_again_requires_a_new_neutral_sample(self):
        self.read(2, left=dict(squeeze=1), right=dict(squeeze=1))
        with self.assertRaises(ValueError):
            self.read(3, state="VISIBLE")
        self.assertFalse(self.q.state()["engaged"])
        self.assertEqual(self.read(4, left=dict(squeeze=1, stick=[0, 1])), [0]*3)
        self.assertFalse(self.q.state()["engaged"])
        self.read(5)
        self.read(6, left=dict(squeeze=1))
        self.assertEqual(self.read(7, left=dict(squeeze=1, stick=[0, 1])), [.5, 0, 0])
