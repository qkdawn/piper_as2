"""Verify the NIOSH archive contract without local assets or network access."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from script.mines import niosh


class NioshTests(unittest.TestCase):
    def test_fuel_cache_retains_authors_and_instances_and_checks_shared_textures(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "models").mkdir()
            models = {}
            for name in ("Jersey Barrier", "Tunnel Tile 1"):
                archive = root / "models" / (name + ".zip")
                with ZipFile(archive, "w") as z:
                    z.writestr("model.config", "<model><author><name>Example</name></author></model>")
                models[name] = (3, "CC-BY-4.0", hashlib.sha256(archive.read_bytes()).hexdigest())
            world = root / "niosh_ex_config_a.sdf"
            includes = "".join(
                f"<include><pose>{x} 0 0 0 0 0</pose>"
                "<uri> https://fuel.ignitionrobotics.org/1.0/OpenRobotics/models/"
                "Jersey Barrier </uri></include>"
                for x in (2, 6)
            )
            world.write_text(f"<sdf><world>{includes}</world></sdf>")
            files = {world.name: hashlib.sha256(world.read_bytes()).hexdigest()}
            with (
                patch.multiple(niosh, FILES=files, MODELS=models, LICENSES={}),
                patch("subprocess.run") as run,
            ):
                niosh.fetch(root)
                refs = niosh._includes(root, "niosh-ex")
                self.assertEqual([i.findtext("pose") for _, i in refs], ["2 0 0 0 0 0", "6 0 0 0 0 0"])
                metadata = json.loads((root / "source.json").read_text(encoding="utf8"))
                item = metadata["files"]["models/Jersey Barrier.zip"]
                self.assertEqual(item["authors"], ["Example"])
                self.assertEqual(item["license"], "CC-BY-4.0")
                self.assertTrue(item["url"].endswith("Jersey%20Barrier/3/Jersey%20Barrier.zip"))
                (root / "models" / "Tunnel Tile 1.zip").write_bytes(b"corrupt texture dependency")
                with self.assertRaisesRegex(ValueError, "Tunnel Tile 1"):
                    niosh._includes(root, "niosh-ex")
                world.write_bytes(b"invalid XML")
                with self.assertRaisesRegex(ValueError, "invalid NIOSH world"):
                    niosh._includes(root, "niosh-ex")
                run.assert_not_called()

    def test_incomplete_download_cannot_replace_a_previous_archive(self):
        with TemporaryDirectory() as temp, patch("subprocess.run") as download:
            archive = Path(temp) / "archive.zip"
            archive.write_bytes(b"previous archive")
            download.side_effect = lambda cmd, check: Path(cmd[-1]).write_bytes(b"partial")
            with self.assertRaisesRegex(ValueError, "checksum mismatch"):
                niosh._download(archive, "unused", hashlib.sha256(b"complete").hexdigest())
            self.assertEqual(archive.read_bytes(), b"previous archive")
            self.assertEqual(list(archive.parent.iterdir()), [archive])
