"""Independent full-ray reference for the rolling LiDAR and IMU."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

import mujoco as mj
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"ros2_ws/src/as2_localization"))
from as2_localization.arena import Arena, ranges
from as2_localization.lidar3d import Lidar3D, gravity_frame
from as2_localization.as2 import HEIGHT


class LidarTest(unittest.TestCase):
    def test_stationary_tilt(self):
        up = np.array([.035, -.02, 1.])
        frame = gravity_frame(up * 9.81)
        np.testing.assert_allclose(frame @ frame.T, np.eye(4), atol=1e-12)
        np.testing.assert_allclose(frame[:3, :3] @ (up/np.linalg.norm(up)), [0, 0, 1], atol=1e-12)
        self.assertEqual(frame[1, 0], 0.)

    def test_offset_scan_and_imu_on_tilting_free_base(self):
        model = mj.MjModel.from_xml_string("""
        <mujoco>
          <option timestep=".002"/>
          <worldbody>
            <geom type="plane" size="0 0 .01"/>
            <body name="base" pos="0 0 .5" euler="12 5 0">
              <freejoint/><geom type="sphere" size=".04"/>
              <site name="origin"/><site name="scanner" pos="0 0 -.12"/>
            </body>
          </worldbody>
          <sensor>
            <velocimeter site="origin"/><gyro site="origin"/><accelerometer site="origin"/>
            <gyro site="scanner"/><accelerometer site="scanner"/>
          </sensor>
        </mujoco>""")
        d = mj.MjData(model)
        sensor = Lidar3D(model, .02, 20, 16, offset=np.array([0., 0., -.12]))
        poses = []
        d.xfrc_applied[1, 3:] = [.1, -.1, .025]
        for i in range(sensor.steps):
            mj.mj_forward(model, d)
            sensor.sample(model, d, i)
            np.testing.assert_allclose(sensor.imu[i, 1:], d.sensordata[9:15], atol=1e-9)
            poses.append((d.site("scanner").xpos.copy(), d.site("scanner").xmat.reshape(3, 3).copy()))
            mj.mj_step(model, d)
        mj.mj_forward(model, d)
        sensor.finish(model, d)
        for t, (origin, matrix) in zip(sensor.imu[:-1, 0], poses):
            rows = sensor.scan[sensor.scan['timestamp'] == t]
            self.assertGreater(len(rows), 0)
            world = np.column_stack([rows[k] for k in 'xyz']) @ matrix.T + origin
            np.testing.assert_allclose(world[:, 2], 0, atol=1e-6)


    def test_clock_and_layout(self):
        plant = Arena()
        with self.assertRaises(ValueError):
            plant.enable_lidar3d(361)
        sensor = plant.enable_lidar3d()
        for i in range(2):
            plant.step((0, 0, 0))
            cloud = sensor.scan
            self.assertEqual(cloud.dtype.itemsize, 26)
            self.assertEqual(cloud.dtype.names, ('x', 'y', 'z', 'intensity', 'ring', 'timestamp'))
            self.assertEqual([f[1] for f in cloud.dtype.fields.values()], [0, 4, 8, 12, 16, 18])
            self.assertTrue(np.all(np.diff(cloud['timestamp']) >= 0))
            np.testing.assert_array_equal(np.unique(cloud['timestamp']), sensor.imu[:-1, 0])
            np.testing.assert_array_equal(np.unique(cloud['ring']), np.arange(128))
            np.testing.assert_allclose(sensor.imu[:, 0], i*.1 + np.arange(21)*.005)
            np.testing.assert_allclose(sensor.imu[:, 1:6], 0)
            np.testing.assert_allclose(sensor.imu[:, 6], 9.81)

    def test_moving_scan_against_individual_rays(self):
        plant, reference = Arena(), Arena()
        # Crate in front of the east wall. Upward beams can clear the
        # crate yet still return from the wall.
        for a in (plant, reference):
            a.obstacle([6.35, 2.5])
        sensor = plant.enable_lidar3d()
        plant.step((.5, .25, 1.))
        az = np.deg2rad(np.arange(-180, 180))[:, None]
        el = np.deg2rad(np.linspace(-25, 15, 128))
        local = np.stack([np.cos(az)*np.cos(el), np.sin(az)*np.cos(el),
                          np.broadcast_to(np.sin(el), (360, 128))], axis=-1)
        d = reference.d
        for i, group in enumerate(np.split(local, 20)):
            a = d.qpos[2]
            d.ctrl[:] = [.5*np.cos(a)-.25*np.sin(a), .25*np.cos(a)+.5*np.sin(a), 1.]
            mj.mj_forward(reference.model, d)
            np.testing.assert_allclose(sensor.imu[i, 1:], d.sensordata[3:9], atol=1e-10)
            rays = group.reshape(-1, 3)
            world = rays @ d.xmat[reference.base].reshape(3, 3).T
            dist = ranges(reference.model, d, d.xpos[reference.base], world, reference.base)
            dist[dist < 0] = np.inf
            floor = np.full_like(dist, np.inf)
            np.divide(-HEIGHT/2, rays[:, 2], out=floor, where=rays[:, 2] < 0)
            dist = np.minimum(dist, floor)
            valid = (dist >= .08) & (dist <= 15)
            expected = rays[valid] * dist[valid, None]
            chunk = sensor.scan[sensor.scan['timestamp'] == sensor.imu[i, 0]]
            actual = np.column_stack([chunk[axis] for axis in 'xyz'])
            np.testing.assert_allclose(actual, expected, atol=1e-6)
            mj.mj_step(reference.model, d)
        self.assertGreater(sensor.imu[-1, 3], 0.)

    def test_ray_window_equals_full_world_across_rebuild_and_crate_motion(self):
        # Include a long wall with a distant center and a wall that enters
        # range only after the scanner moves beyond the initial window.
        walls = [(100+i, 2., 100.5+i, 2.5) for i in range(1001)]
        walls.extend([(-1., 4., 120., 4.25), (24., -3., 24.5, 5.)])
        terrain = SimpleNamespace(boxes=walls, fits=lambda point, radius: True,
                                  surface=lambda point: (0., (0., 0.)))
        plant, reference = Arena(terrain), Arena(terrain)
        sensor = plant.enable_lidar3d()
        reference.lidar3d = Lidar3D(reference.model, .1)
        for x, crate in [(0., None), (7.99, [12., 0.]), (10., [14., .25]), (10., None)]:
            for a in (plant, reference):
                a.d.qpos[0] = x
                a.obstacle(crate)
                a.step((.55, .1, .2))
            np.testing.assert_array_equal(sensor.imu, reference.lidar3d.imu)
            np.testing.assert_array_equal(sensor.scan, reference.lidar3d.scan)

    def test_survey_uses_provided_pose(self):
        plant = Arena()
        goals = [(1., .2)]
        self.assertEqual(plant.survey(goals, pose=(1., .2, .8)), (0., 0., 0.))
        self.assertEqual(goals, [])

    def test_collision_remains_observable(self):
        plant = Arena()
        plant.obstacle([1.2, 0.])
        sensor = plant.enable_lidar3d(100, 16)
        for _ in range(15):
            plant.step((.8, 0, 0))
            if plant.contacts:
                break
        self.assertGreater(plant.contacts, 0)
        self.assertAlmostEqual(sensor.imu[-1, 0], plant.d.time)


if __name__ == '__main__':
    unittest.main()
