"""The Nav2 raster, localization cloud, and trajectory must stay in one frame."""
import json
from pathlib import Path
import tempfile
import unittest

from tests.fixtures.as2_fixture import require_dds

require_dds()
import numpy as np
from mapping.grid.alignment import rotate_map
from mapping.grid.direction import estimate_rotation
from mapping.grid.grid_io import read_map
from mapping.jobs.map_jobs import write_map
from mapping.registration.local_map import read_cloud, verified_geometry


class AlignmentTest(unittest.TestCase):
    def test_wall_correction_uses_map_y_up_and_ignores_scan_boundary(self):
        import cv2
        pixels = np.full((220, 220), 127, dtype=np.uint8)
        corners = cv2.boxPoints(((110, 110), (160, 96), 17)).round().astype(np.int32)
        grid = dict(width=220, height=220, pixels=pixels)
        cv2.fillConvexPoly(pixels, corners, 254)
        self.assertIsNone(estimate_rotation(grid))
        cv2.polylines(pixels, [corners], True, 0, 3)
        self.assertAlmostEqual(estimate_rotation(grid), -17, delta=1)

    def test_rotated_bundle_preserves_cell_centers_and_provenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            info = dict(algorithm="FAST-LIO2", pcd="pcd-" + "0"*64)
            grid = dict(width=2, height=1, resolution=.5, origin=[1, 2], pixels=[0, 254],
                        track=[[1.25, 2.25]], track3d=[[1.25, 2.25, 1]])
            xyz = np.array(grid["track3d"], dtype="<f4")
            pose = np.eye(4)
            pose[:3, 3] = xyz[0]
            registration = dict(map_T_camera_init=pose.tolist())
            write_map(folder, info, grid, xyz, [dict(map_T_sensor=pose.tolist())], registration)
            xyz.tofile(folder / "static.xyz")
            rotated = rotate_map(folder, 90)
            result = read_map(folder)
            self.assertEqual(result["origin"], [-2.5, 1])
            self.assertEqual((result["width"], result["height"], result["pixels"]), (1, 2, [0, 254]))
            _, trajectory, frame = verified_geometry(folder, rotated, result["version"])
            expected = [-2.25, 1.25, 1]
            self.assertEqual(json.loads((folder/"grid.json").read_bytes())["track"], [expected[:2]])
            np.testing.assert_allclose(read_cloud(folder/"map.pcd"), [expected])
            np.testing.assert_allclose(np.fromfile(folder/"static.xyz", "<f4"), expected)
            sensor = json.loads(trajectory)[0]["map_T_sensor"]
            self.assertEqual(sensor, json.loads(frame)["map_T_camera_init"])
            np.testing.assert_allclose(np.array(sensor)[:3, 3], expected)
            np.testing.assert_allclose(np.array(sensor)[:3, 0], [0, 1, 0])
            (folder/"poses.json").write_text("[]")
            with self.assertRaisesRegex(ValueError, "poses.json"):
                rotate_map(folder, -90)
