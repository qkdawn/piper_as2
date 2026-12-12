from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
from lab.maps import Grid, Scenes, example


class MapTests(unittest.TestCase):
    def test_path_clearance_and_transient(self):
        m = example()
        grid = Grid(m)
        goal = m["goals"]["实验台前"][:2]
        path = grid.plan(m["start"], goal)["points"]
        self.assertEqual(path[-1], tuple(goal))
        self.assertTrue(all(grid.edge(p, q) for p, q in zip(path, path[1:])))
        self.assertNotIn((16, 20), grid.free)
        self.assertEqual(grid.speed((28, 5)), .25)
        with self.assertRaises(ValueError):
            Grid(m, [(10, i) for i in range(16, 21)]).plan(m["start"], goal)
        self.assertEqual(Grid(m).plan(m["start"], goal)["points"], path)

    def test_no_corner_cut(self):
        g = Grid(example())
        g.free = {(2, 2), (3, 3)}
        with self.assertRaises(ValueError):
            g.plan([2, 2], [3, 3])
        with self.assertRaises(ValueError):
            g.plan([2.5, 2], [3, 3])

    def test_version_persist_and_stale_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "maps.json"
            s = Scenes(f)
            first = s.active
            s.edit(first, "goal", dict(name="门", point=[3, 3], yaw=-30))
            second = s.active
            self.assertEqual(Scenes(f).current["goals"]["门"], [3, 3, -30])
            with self.assertRaises(ValueError):
                s.edit(first, "new", dict(name="其他"))
            with self.assertRaises(ValueError):
                s.edit(second, "zone", dict(kind="blocked", a=[3, 3], b=[5, 5]))
            s.edit(second, "select", dict(id=first))
            self.assertNotIn("门", Scenes(f).current["goals"])
            s.edit(first, "remove_zone", dict(index=1))
            self.assertEqual(s.current["version"], 3)
            s.edit(s.active, "new", dict(name="第二场景"))
            self.assertEqual(s.current["version"], 1)
            self.assertEqual(len(s.list()), 4)
