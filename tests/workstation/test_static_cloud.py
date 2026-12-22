"""Use the same Python environment as the static-map exporter."""
import importlib.util
from pathlib import Path
import tempfile
import unittest


@unittest.skipUnless(importlib.util.find_spec("dufomap"), "Requires the static-map environment")
class StaticCloud(unittest.TestCase):
    def test_moving_occluder_in_front_of_wall(self):
        import numpy as np
        from scripts.mapping.static_cloud import static_cloud

        y, z = np.mgrid[-2:2:.025, -1:1:.025]
        wall = np.stack([np.full_like(y, 4), y, z], axis=-1).reshape(-1, 3)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with (root / "xyz.bin").open("wb") as cloud, (root / "rays.txt").open("w") as rays:
                for key, center in enumerate(np.linspace(-.7, .7, 12), 1):
                    points = wall.copy()
                    # The nearer object replaces the wall return on each occluded ray.
                    points[(abs(y.ravel()/2-center) < .18) & (abs(z.ravel()) < .65)] *= .5
                    points.astype("<f4").tofile(cloud)
                    print(key, len(points), 0, 0, 0, 0, file=rays)
            result = static_cloud(root)
        self.assertGreater(len(result), 2800)
        self.assertTrue(np.all(np.abs(result[:, 0]-4) <= .05))

    def test_stream_reclassifies_a_previous_snapshot(self):
        import numpy as np
        from scripts.mapping.static_cloud import StreamingMap

        y, z = np.mgrid[-2:2:.025, -1:1:.025]
        wall = np.stack([np.full_like(y, 4), y, z], axis=-1).reshape(-1, 3).astype('<f4')
        blocked = wall.copy()
        blocked[abs(blocked[:, 1]) < .6] *= .5
        model = StreamingMap()
        model.add(blocked, [0, 0, 0])
        self.assertTrue(np.any(model.snapshot()[:, 0] < 3))
        model.add(wall, [0, 0, 0])
        cleared = model.snapshot()
        self.assertGreater(len(cleared), 2800)
        self.assertTrue(np.all(np.abs(cleared[:, 0] - 4) <= .05))
