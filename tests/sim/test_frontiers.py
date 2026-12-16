"""Replay-only checks for wall changes and exploration ownership."""
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"ros2_ws/src/as2_localization"))
from as2_localization.frontiers import Explorer, Openings


class ChangeTest(unittest.TestCase):
    def setUp(self):
        cells = np.zeros((160,160),np.int8)
        cells[:,120] = 100
        grid = NS(info=NS(resolution=.05, width=160, height=160,
                  origin=NS(position=NS(x=-4., y=-4.))),data=cells.ravel())
        self.detector = Openings(grid)

    def test_no_return_or_temporary_cover(self):
        for d in [float("inf"),15.,.5]:
            for x in [-1.,-.4,.2]:
                self.assertEqual(self.detector.observe([x,0.,0.],np.full(180,d)),[])

    def test_opening(self):
        rays = np.full(180, np.inf)
        rays[83:98] = 5.
        for x in [-1.,-1.,-1.,-.4]:
            self.assertEqual(self.detector.observe([x,0.,0.],rays),[])
        changes = self.detector.observe([.2,0.,0.],rays)
        self.assertTrue(any(abs(x-2.) < .25 and abs(y)<.3 for x,y in changes))

    def test_busy_or_unlocalized(self):
        explorer = Explorer()
        self.addCleanup(explorer.close)
        for localized,phase in ((False,"ready"),(True,"running"),(True,"starting")):
            node = NS(has_localization=lambda:localized,phase=phase)
            explorer.request(node)
            self.assertFalse(explorer.active)
            self.assertEqual(node.phase,phase)
