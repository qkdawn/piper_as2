"""Exercise the Koutzi loader without a mine download, Gazebo or a running simulator."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from script.mines import persephone


class PersephoneTests(unittest.TestCase):
    def test_world_uses_the_same_translated_mesh_for_rendering_and_collision(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            world = root / "worlds" / "mine.sdf"
            world.parent.mkdir()
            raw = (
                b"<sdf><world><!-- multiple robots-><!-- light -->"
                b"<include><uri>model://mine</uri></include></world></sdf>"
            )
            world.write_bytes(raw)
            model = root / "meshes" / "mine" / "model.sdf"
            model.parent.mkdir(parents=True)
            mesh = "<geometry><mesh><uri>model://mine/meshes/rock.obj</uri></mesh></geometry>"
            xml = (
                "<sdf><model><pose>27 9.5 1.5 0 0 0</pose><link>"
                f"<collision>{mesh}</collision><visual>{mesh}</visual></link></model></sdf>"
            )
            model.write_text(xml)
            obj, pose = persephone._model(root, "mine")
            self.assertEqual(obj, model.parent / "meshes" / "rock.obj")
            self.assertEqual(pose, (27, 9.5, 1.5))
            self.assertEqual(world.read_bytes(), raw)
            model.write_text(xml.replace("rock.obj", "other.obj", 1))
            with self.assertRaisesRegex(ValueError, "Visual and collision"):
                persephone._model(root, "mine")

    def test_bad_redownload_preserves_the_last_file_and_a_valid_cache_stays_offline(self):
        with TemporaryDirectory() as tmp:
            obj = Path(tmp) / "example.obj"
            obj.write_bytes(b"hello world\n")

            def valid(path):
                return persephone._blob(path) == "3b18e512dba79e4c8300dd08aeb37f8e728b8dad"

            with patch("subprocess.run") as run:
                persephone._get(obj, "unused", valid)
                run.assert_not_called()
                obj.write_bytes(b"old version")
                run.side_effect = lambda args, check: Path(args[-1]).write_bytes(b"partial")
                with self.assertRaisesRegex(ValueError, "checksum mismatch"):
                    persephone._get(obj, "unused", valid)
                self.assertEqual(obj.read_bytes(), b"old version")
                run.side_effect = lambda args, check: Path(args[-1]).write_bytes(b"hello world\n")
                persephone._get(obj, "unused", valid)
                self.assertTrue(valid(obj))
