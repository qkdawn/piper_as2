"""Replay-only checks for exploration ownership."""
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"ros2_ws/src/as2_localization"))
from as2_localization.frontiers import Explorer


class ExplorerTest(unittest.TestCase):
    def test_busy_or_unlocalized(self):
        explorer = Explorer()
        self.addCleanup(explorer.close)
        for localized,phase in ((False,"ready"),(True,"running"),(True,"starting")):
            node = NS(has_localization=lambda:localized,phase=phase)
            explorer.request(node)
            self.assertFalse(explorer.active)
            self.assertEqual(node.phase,phase)
