"""Exercise the same terrain, body, and laser used in the ROS node, without ROS."""

import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ros2_ws/src/as2_localization"))
from as2_localization.arena import Arena  # noqa: E402
from as2_localization.as2 import SWEEP_RADIUS
from as2_localization.mines import Terrain  # noqa: E402


@unittest.skipUnless((ROOT / ".cache/sim-scenes/packages/numba").is_dir(), "optional mine importer")
class TerrainProjection(unittest.TestCase):
    def test_continuous_upper_seam_is_selected_but_the_rock_is_not_a_floor(self):
        with patch.object(sys, "path", [str(ROOT / ".cache/sim-scenes/packages"), str(ROOT), *sys.path]):
            from script.mines.terrain import height_grid, rectangles

            # Overlapping decks as found at the joints between NIOSH tiles.
            # The higher skin rises by 4 cm and continues past the lower one.
            vertices, faces, solids = [], [], []
            for x0, x1, y0, y1, z0, z1, solid in [
                (-2, 0.5, -1, 1, 0.0, 0.0, False),
                (0.1, 2, -1, 1, 0.04, 0.04, False),
                (1, 1.5, -0.2, 0.2, 0.04, 0.04, True),
            ]:
                i = len(vertices)
                vertices.extend([[x0, y0, z0], [x1, y0, z1], [x1, y1, z1], [x0, y1, z0]])
                faces.extend([[i, i + 1, i + 2], [i, i + 2, i + 3]])
                solids.extend([solid, solid])
            mesh = SimpleNamespace(
                vertices=np.array(vertices),
                faces=np.array(faces),
                bounds=np.array([[-2, -1, 0.0], [2, 1, 0.04]]),
                face_attributes={"solid": np.array(solids)},
            )
            floor, grid = height_grid(mesh, 0.05)
            ix, iy = [int(-grid[k] / 0.05) for k in ("x", "y")]
            self.assertAlmostEqual(floor[iy, ix + 6], 0.04)
            self.assertAlmostEqual(floor[iy, ix + 34], 0.04)
            self.assertTrue(np.isnan(floor[iy, ix + 23]))
            walls = rectangles(floor, grid)
            self.assertTrue(any(0.95 < x < 1.05 and y <= 0 <= v for x, y, u, v in walls))


class ProjectedMine(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        directory = self.root / "test-mine"
        directory.mkdir()
        # Two opposite walls and an overhang at x=1.2, open to the south.
        walls = [[-2, 1.5, 3, 1.6], [-2, -1.6, 3, -1.5], [1.2, -0.3, 1.3, 1.5]]
        floor = np.broadcast_to(np.arange(-60, 61) * 0.005, (121, 121))
        files = {"height.bin": floor.astype("<f4").tobytes(), "walls.bin": np.array(walls, "<f4").tobytes()}
        for name, data in files.items():
            (directory / name).write_bytes(data)
        meta = dict(
            id=directory.name,
            survey=[[0.5, 0]],
            patrol=[[0.5, 0], [0.7, 0]],
            goal=[0.7, 0, 90],
            terrain=dict(x=-3.025, y=-3.025, res=0.05, w=121, h=121),
            boxes=len(walls),
            hashes={name: hashlib.sha256(data).hexdigest() for name, data in files.items()},
        )
        meta["version"] = hashlib.sha256(json.dumps(meta, sort_keys=True).encode()).hexdigest()
        (directory / "scene.json").write_text(json.dumps(meta))

    def test_climb_laser_and_contact_boundary(self):
        terrain = Terrain("test-mine", root=self.root)
        plant = Arena(terrain)
        np.testing.assert_allclose(plant.scan()[[45, 90, 135]], [1.5, 1.2, 1.5], atol=0.001)
        for _ in range(11):
            plant.step((0.5, 0.0, 0.0))
        z, slope = terrain.surface(plant.d.qpos[:2])
        self.assertAlmostEqual(z, plant.d.qpos[0] * 0.1, places=5)
        np.testing.assert_allclose(slope, [0.1, 0.0], atol=1e-5)
        self.assertEqual(plant.contacts, 0)
        self.assertAlmostEqual(plant.scan()[90] + plant.d.qpos[0], 1.2, places=5)
        for _ in range(20):
            plant.step((0.5, 0.0, 0.0))
        self.assertGreater(plant.contacts, 0)
        self.assertAlmostEqual(plant.d.qpos[0], 1.2 - SWEEP_RADIUS, delta=0.01)

    def test_invalid_source_never_falls_back_to_the_indoor_room(self):
        with self.assertRaises(ValueError):
            Terrain("../test-mine", root=self.root)
        with self.assertRaises(ValueError):
            Terrain("test-mine", "old", root=self.root)
        (self.root / "test-mine" / "height.bin").write_bytes(b"damaged")
        with self.assertRaises(ValueError):
            Terrain("test-mine", root=self.root)
