"""Map transfer tests run without ROS, sockets, SDK or a simulator."""
import base64
import hashlib
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

spec = importlib.util.spec_from_file_location('nav_runtime', Path(__file__).parents[1]/'onboard/nav_runtime.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class Runtime:
    def __init__(self): self.phase, self.closed = 'localizing', False
    def snapshot(self): return dict(phase=self.phase, error='')
    def close(self): self.closed = True


class MapRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.launched = []
        def launch(folder, map_id):
            runtime = Runtime()
            self.launched.append((folder,map_id,runtime))
            return runtime
        self.manager = m.MapRuntime(self.folder.name, launch)
        self.addCleanup(self.manager.close)
        self.map = 'a'*32
    def bundle(self, map_id=None, **update):
        key = map_id or self.map
        grid = dict(width=2,height=2,resolution=.05,origin=[-1,2,.1],
                    pixels=base64.b64encode(bytes([0,254,205,100])).decode())
        grid.update(update)
        return json.dumps(dict(mapId=key,grid=grid)).encode()
    def begin(self, payload=None, key=None):
        key = key or self.map
        payload = payload or self.bundle(key)
        begin=dict(op='map_begin',mapId=key,size=len(payload),sha=hashlib.sha256(payload).hexdigest())
        self.manager.command(begin)
        return payload,begin
    def chunk(self, raw, offset=0, key=None):
        return self.manager.command(dict(op='map_chunk',mapId=key or self.map,offset=offset,
                     data=base64.b64encode(raw).decode()))
    def commit(self, key=None):
        return self.manager.command(dict(op='map_commit',mapId=key or self.map))
    def loaded(self):
        payload,_=self.begin()
        self.chunk(payload)
        self.commit()
        self.launched[-1][2].phase='ready'
        self.assertEqual(self.manager.snapshot()['mapId'],self.map)
    def test_flip_dimensions_origin_and_only_ready_marks_active(self):
        raw,_ = self.begin()
        self.chunk(raw)
        s = self.commit()
        self.assertIsNone(s['mapId'])
        self.assertEqual(s['phase'],'localizing')
        folder = self.launched[0][0]
        self.assertEqual((folder/'map.pgm').read_bytes(),b'P5\n2 2\n255\n'+bytes([205,100,0,254]))
        cfg=json.loads((folder/'map.yaml').read_text())
        self.assertEqual(cfg['origin'],[-1,2,.1])
        self.assertEqual(cfg['resolution'],.05)
        self.assertGreater(205/255, cfg['free_thresh'])
        self.launched[0][2].phase='ready'
        self.assertEqual(self.manager.snapshot()['mapId'],self.map)
        self.commit()
        self.assertEqual(len(self.launched),1)
    def test_begin_chunk_retries_and_order(self):
        raw,begin=self.begin()
        self.chunk(raw[:11])
        self.manager.command(begin)
        self.chunk(raw[:11])
        self.assertEqual(self.manager.snapshot()['upload']['nextOffset'],11)
        for data,offset in [(b'bad',0),(raw[15:],15)]:
            with self.assertRaises(ValueError):self.chunk(data,offset)
        with self.assertRaises(ValueError):self.commit()
        self.chunk(raw[11:],11)
        self.commit()
        self.assertEqual(len(self.launched),1)
    def test_failed_transfer_keeps_previous_map_and_runtime(self):
        self.loaded()
        previous=self.launched[0][2]
        other='b'*32
        raw,_=self.begin(key=other)
        self.chunk(b'x'*len(raw),key=other)
        with self.assertRaisesRegex(ValueError,'摘要'):self.commit(other)
        self.assertFalse(previous.closed)
        self.assertEqual(self.manager.snapshot()['mapId'],self.map)
        self.assertTrue((Path(self.folder.name)/self.map/'map.pgm').exists())
    def test_invalid_grid_never_launches_or_replaces(self):
        for changes in [dict(width=-1),dict(height=True),dict(resolution=0),dict(origin=[0,0,float('nan')]),dict(pixels='AA==')]:
            raw,_=self.begin(self.bundle(**changes))
            self.chunk(raw)
            with self.assertRaises(ValueError):self.commit()
        self.assertEqual(self.launched,[])
    def test_same_identity_cannot_replace_different_map(self):
        self.loaded()
        raw,_=self.begin(self.bundle(origin=[9,9,0]))
        self.chunk(raw)
        with self.assertRaisesRegex(ValueError,'不同内容'):self.commit()
        self.assertFalse(self.launched[0][2].closed)
    def test_path_escape_and_launch_failure_are_explicit(self):
        with self.assertRaises(ValueError): self.begin(key='../map')
        for key in ['a'*32,'b'*64,'pcd-'+'c'*64]:self.assertEqual(m.identity(key),key)
        raw,_=self.begin()
        self.chunk(raw)
        def fail(*args):raise OSError('Nav2 missing')
        self.manager.launcher=fail
        with self.assertRaisesRegex(ValueError,'Nav2 missing'):self.commit()
        self.assertEqual(self.manager.snapshot()['phase'],'error')
        self.assertIsNone(self.manager.snapshot()['mapId'])
        self.assertTrue((Path(self.folder.name)/self.map/'map.pgm').exists())
    def test_failed_localization_invalidates_active_identity(self):
        self.loaded()
        self.launched[0][2].phase='localizing'
        self.assertIsNone(self.manager.snapshot()['mapId'])


if __name__=='__main__':unittest.main()
