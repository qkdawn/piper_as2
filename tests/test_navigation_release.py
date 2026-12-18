"""Release identity and packaging tests. SSH commands are never called."""
import hashlib
import importlib.util
import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('deployment_navigation',Path(__file__).parents[1]/'script/deploy-navigation.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)


class ReleaseTests(unittest.TestCase):
    def test_prepare_is_reproducible_detects_tamper_and_keeps_source_exact(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);source=root/'baseline.py';source.write_bytes(b'# exact\r\n')
            names=m.DEFAULT_FILES+['lio_registration.py','recorded_obstacles.py','as2.py']
            files={name:source for name in names}
            with patch.object(m,'sources',return_value=files):
                release=m.prepare(root/'out')
                self.assertEqual(m.prepare(root/'out'),release)
            self.assertEqual((release/'lio_registration.py').read_bytes(),source.read_bytes())
            (release/'lio_registration.py').write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError,'digest'):m.verify(release)
    def test_missing_inputs_fail_without_network(self):
        with TemporaryDirectory() as folder:
            doc=Path(folder)/'inputs.json';doc.write_text(json.dumps({'navigation.py':str(Path(folder)/'missing.py')}))
            with self.assertRaisesRegex(ValueError,'Missing release'):m.sources(doc)
    def test_input_manifest_cannot_escape_release_directory(self):
        with TemporaryDirectory() as folder:
            doc=Path(folder)/'inputs.json';doc.write_text(json.dumps({'../escape':'somewhere'}))
            with self.assertRaisesRegex(ValueError,'filename'):m.sources(doc)
    def test_manifest_name_digest_identifies_all_payloads(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);bad=root/('nav-'+'a'*16)
            bad.mkdir();(bad/'SHA256SUMS').write_text('')
            with self.assertRaisesRegex(ValueError,'identity'):m.verify(bad)

    @unittest.skipUnless(os.name=='posix','Requires POSIX file/symlink semantics')
    def test_legacy_actual_unit_restores_on_rollback_and_failed_activation(self):
        for fail in (False,True):
            with self.subTest(failed_activation=fail),TemporaryDirectory() as folder:
                root=Path(folder);platform=root/'as2_platform';platform.mkdir()
                previous=platform/'nav-web-53c167401834';previous.mkdir()
                (previous/'as2-navigation.service').write_text('old archived unit')
                release=platform/('nav-'+'a'*16);release.mkdir()
                source=Path(__file__).parents[1]/'onboard/activate-navigation.sh'
                (release/'activate-navigation.sh').write_bytes(source.read_bytes())
                (release/'verify-navigation.sh').write_text('exit 0\n')
                (release/'as2-navigation.service').write_text('new unit')
                (platform/'navigation-current').symlink_to(previous.name)
                units=root/'.config/systemd/user';units.mkdir(parents=True)
                unit=units/'as2-navigation.service';unit.write_text('actual edited installed unit')
                tools=root/'bin';tools.mkdir()
                systemctl=tools/'systemctl'
                systemctl.write_text('#!/bin/bash\nif [[ $* == *"enable --now"* && ${FAIL_ACTIVATION:-0} == 1 ]]; then exit 1; fi\nexit 0\n')
                systemctl.chmod(0o755)
                env=dict(os.environ,HOME=str(root),PATH=str(tools)+os.pathsep+os.environ['PATH'],FAIL_ACTIVATION='1' if fail else '0')
                result=subprocess.run(['bash',str(release/'activate-navigation.sh')],env=env,capture_output=True,text=True)
                if fail:self.assertNotEqual(result.returncode,0)
                else:
                    self.assertEqual(result.returncode,0,result.stderr)
                    self.assertEqual(os.readlink(platform/'navigation-current'),release.name)
                    result=subprocess.run(['bash',str(release/'activate-navigation.sh'),'--rollback'],env=env,capture_output=True,text=True)
                    self.assertEqual(result.returncode,0,result.stderr)
                self.assertEqual(os.readlink(platform/'navigation-current'),previous.name)
                self.assertEqual(unit.read_text(),'actual edited installed unit')
                self.assertFalse(unit.is_symlink())


if __name__=='__main__':unittest.main()
