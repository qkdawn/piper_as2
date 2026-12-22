"""Exercise the production AS2 volume codec and C++ narrow phase without ROS."""
from pathlib import Path
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
import unittest

import numpy as np

from onboard.perception.lidar.nav_terrain import collision_volume, project


class VolumeTests(unittest.TestCase):
    def setUp(self):
        torso = np.eye(4)
        torso[2, 3] = .4
        self.model = SimpleNamespace(
            shapes=[('base_link', torso, 'box', [.2, .1, .08])] * 29 +
                   [('leg', np.eye(4), 'cylinder', [.02, .08]),
                    ('foot', np.eye(4), 'sphere', .03)],
            mount=np.eye(4), pitch=.002, grids={})
        self.frames = {k: np.eye(4) for k in ('base_link', 'leg', 'foot')}
        self.frames['leg'][:3, 3] = [.3, .1, .15]
        self.frames['foot'][:3, 3] = [.3, .1, .03]
        self.model.poses = lambda q: self.frames

    def test_projection_preserves_grid_and_global(self):
        height = np.full((128, 128), .025)
        bits = np.zeros((24, 128, 128), np.uint8)
        bits[12] = 1
        bits[19, 64, 69] = 1
        args = height, bits, np.eye(3), np.eye(4), self.model, None
        before = project(*args, split_layers=True)
        after = project(*args, split_layers=True, with_volume=True)
        for a, b in zip(before[:2], after[:2]):
            np.testing.assert_array_equal(a, b)
        np.testing.assert_allclose(np.frombuffer(after[3], '<f4', offset=31*60),
                                   [.275, .025, .375])
        self.frames['foot'][0, 3] = np.nan
        with self.assertRaises(ValueError):
            collision_volume(self.model, self.frames, np.eye(4), np.zeros((0, 3)))

    @unittest.skipUnless(shutil.which('g++'), 'C++17 compiler required')
    def test_local_pose_and_height(self):
        with tempfile.TemporaryDirectory() as temp:
            exe = Path(temp)/'volume.exe'
            folder = Path(__file__).resolve().parents[2]/'onboard/perception/lidar'
            subprocess.run(['g++', '-std=c++17', '-I', str(folder), '-x', 'c++',
                            '-', '-o', str(exe)], check=True, input=b"""
#include "as2_volume.hpp"
#include <fstream>
#include <iostream>
int main(int argc, char **argv){
  std::ifstream f(argv[1], std::ios::binary);
  std::vector<uint8_t> data((std::istreambuf_iterator<char>(f)), {});
  try {
    as2::Volume v(data.data(),data.size());
    std::cout<<v.hit(0,0,0)<<v.hit(0,0,1.5707963f)<<v.hit(.6f,0,0);
    v.tx=1; v.ty=2; v.cosine=0; v.sine=1;
    std::cout<<v.hit(1,2,1.5707963f);
  } catch(const std::invalid_argument &){std::cout<<"invalid";}
}
""")
            def check(xyz, expected, truncate=False):
                data = collision_volume(self.model, self.frames, np.eye(4), np.array([xyz]))
                frame = Path(temp)/'frame'
                frame.write_bytes(data[:-1] if truncate else data)
                self.assertEqual(subprocess.check_output([exe, frame]), expected)
            check([0, 0, .11], b'0000')
            check([0, 0, .4], b'1101')
            check([.6, 0, .4], b'0010')
            check([.3, .1, .15], b'1001')
            check([-.1, .3, .15], b'0100')
            check([.35, .1, .03], b'1001')
            self.frames['foot'][0, 3] = -.3
            check([.35, .1, .03], b'0010')
            check([.35, .1, .03], b'invalid', truncate=True)
