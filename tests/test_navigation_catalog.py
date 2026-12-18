"""Actual map catalog/HTTP worker contract using isolated files, no device."""
import hashlib
import json
import os
import subprocess
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tests.as2_fixture import LoopbackCase, isolated_dashboard

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'web'))
from runtime_config import DDS_PYTHON


@unittest.skipUnless(DDS_PYTHON.is_file() and (ROOT/'.cache/sdk2py').is_dir(), 'Requires idle data worker runtime')
class NavigationCatalog(LoopbackCase):
    def test_real_catalog_grid_preserves_map_identity_and_coordinates(self):
        import resource_store
        with TemporaryDirectory(dir=ROOT/'.cache') as temporary:
            home = Path(temporary)
            key = 'b'*32
            folder = home/'maps'/key
            folder.mkdir(parents=True)
            metadata = b'image: map.pgm\nmode: trinary\nresolution: 0.05\norigin: [-1,2,0.25]\nnegate: 0\noccupied_thresh: 0.65\nfree_thresh: 0.196\n'
            pgm = b'P5\n3 2\n255\n'+bytes([0,254,127,254,0,127])
            (folder/'map.yaml').write_bytes(metadata)
            (folder/'map.pgm').write_bytes(pgm)
            (folder/'info.json').write_text(json.dumps(dict(id=key,name='隔离接口测试地图',
                source='offline-fixture',hasGrid=True,frame='map')))
            with patch.object(resource_store,'HOME',home), patch.dict(os.environ,AS2_RESOURCE_HOME=str(home)):
                self.serve(isolated_dashboard())
                catalog = self.request('/sensors/maps/list',timeout=15)
                entry = next(item for item in catalog if item['id']==key)
                self.assertEqual(entry['name'],'隔离接口测试地图')
                grid = self.request('/sensors/maps/grid?id='+key)
                self.assertEqual((grid['width'],grid['height'],grid['resolution']),(3,2,.05))
                self.assertEqual(grid['origin'],[-1.,2.])
                self.assertEqual(grid['yaw'],.25)
                self.assertEqual(grid['pixels'],[254,0,127,0,254,127])
                self.assertEqual(grid['version'],hashlib.sha256(metadata+pgm).hexdigest())
                self.request('/sensors/maps/grid?id='+'c'*32,expected=404)
                self.assertEqual((folder/'map.yaml').read_bytes(),metadata)
                self.assertEqual((folder/'map.pgm').read_bytes(),pgm)
                if os.environ.get('AS2_TEST_BROWSER')=='1':
                    subprocess.run(['node','tests/browser-live-navigation.cjs',str(self.app.server_port),'--catalog'],
                                   cwd=ROOT,check=True,timeout=70)
