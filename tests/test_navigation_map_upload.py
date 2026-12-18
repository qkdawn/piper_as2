"""Map upload protocol with a local uSLAM peer. No network or robot."""
import base64
import hashlib
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'web'))
from navigation_live import NavigationSession

class Peer:
    is_connected = True
    def __init__(self):
        self.commands=[]
        self.data=bytearray()
        self.epoch='peer-test'
    def subscribe(self, topic, callback):
        self.receive=callback
        return lambda:None
    def publish(self, topic, data):
        c=json.loads(data.removeprefix('as2nav/'))
        self.commands.append(c)
        state=dict(epoch=self.epoch,ack=c.get('id'),available=False,mapId='',phase='loading')
        if c['op']=='map_begin':
            self.size,self.sha=c['size'],c['sha']
        if c['op']=='map_chunk':
            assert len(self.data)==c['offset']
            self.data.extend(base64.b64decode(c['data']))
            state['upload']={'nextOffset':len(self.data)}
        if c['op']=='map_commit':
            assert len(self.data)==self.size
            assert hashlib.sha256(self.data).hexdigest()==self.sha
            state.update(candidateMapId=c['mapId'],phase='localizing')
        self.receive({'data':'AS2NAV '+json.dumps(state)})

class MapUpload(unittest.TestCase):
    def test_chunk_bytes_ack_and_no_motion(self):
        peer=Peer();nav=NavigationSession(peer)
        peer.receive({'data':'AS2NAV '+json.dumps(dict(epoch=peer.epoch))})
        payload=bytes(range(256))*100
        with patch('navigation_live.map_bundle',return_value=payload):
            nav.action({'op':'load_map','mapId':'a'*32})
            nav.transfer.join(2)
        self.assertFalse(nav.transfer.is_alive())
        self.assertEqual(bytes(peer.data),payload)
        self.assertEqual(nav.snapshot()['phase'],'localizing')
        self.assertFalse(nav.snapshot()['available'])
        self.assertEqual([c['op'] for c in peer.commands],['map_begin']+['map_chunk']*4+['map_commit'])
        nav.close()

    def test_loading_or_failed_map_cannot_start_task(self):
        peer=Peer();nav=NavigationSession(peer)
        for name,value in [('uploading','a'*32),('upload_error','地图无效')]:
            setattr(nav,name,value)
            with self.assertRaises(ValueError):nav.action({'op':'start'})
            setattr(nav,name,None if name=='uploading' else '')
        self.assertEqual(peer.commands,[])
        nav.close()

    def test_remote_error_stops_transfer_and_disables_old_map(self):
        class Reject(Peer):
            def publish(self, topic, data):
                c=json.loads(data.removeprefix('as2nav/'))
                self.commands.append(c)
                self.receive({'data':'AS2NAV '+json.dumps(dict(epoch=self.epoch,
                    ack=c['id'],error='地图校验失败',available=True,mapId='old',phase='ready'))})
        peer=Reject();nav=NavigationSession(peer)
        peer.receive({'data':'AS2NAV '+json.dumps(dict(epoch=peer.epoch))})
        with patch('navigation_live.map_bundle',return_value=b'map'):
            nav.action({'op':'load_map','mapId':'b'*32})
            nav.transfer.join(2)
        self.assertEqual([c['op'] for c in peer.commands],['map_begin'])
        self.assertFalse(nav.snapshot()['available'])
        self.assertEqual(nav.snapshot()['note'],'地图校验失败')
        nav.close()


class MapBundle(unittest.TestCase):
    def test_original_pcd_and_registration_metadata_are_preserved(self):
        from tempfile import TemporaryDirectory
        from navigation_live import map_bundle
        with TemporaryDirectory() as temporary:
            folder=Path(temporary)
            original=b"# original native PCD bytes\nDATA binary\n\x00\xff\x13"
            (folder/'map.pcd').write_bytes(original)
            (folder/'info.json').write_text(json.dumps(dict(id='a'*32,mode='onboard',frame='camera_init',height=.42)))
            (folder/'registration.json').write_text(json.dumps(dict(sensorHeight=.42,mapFrame='camera_init')))
            grid=dict(width=2,height=2,resolution=.05,origin=[-1,2],yaw=.2,pixels=[0,127,254,0])
            with patch('resource_store.find',return_value=folder), patch('walk.read_map',return_value=grid):
                bundle=json.loads(map_bundle('a'*32))
            self.assertEqual(base64.b64decode(bundle['cloud']['data']),original)
            self.assertEqual(bundle['cloud']['sha256'],hashlib.sha256(original).hexdigest())
            self.assertEqual(bundle['metadata']['info']['frame'],'camera_init')
            self.assertEqual(bundle['metadata']['registration']['sensorHeight'],.42)
            self.assertEqual(bundle['grid']['origin'],[-1,2,.2])
            self.assertEqual(base64.b64decode(bundle['grid']['pixels']),bytes(grid['pixels']))

    def test_grid_without_native_pcd_is_rejected(self):
        from tempfile import TemporaryDirectory
        from navigation_live import map_bundle
        with TemporaryDirectory() as temporary:
            folder=Path(temporary)
            (folder/'info.json').write_text('{}')
            grid=dict(width=1,height=1,resolution=.05,origin=[0,0],pixels=[254])
            with patch('resource_store.find',return_value=folder), patch('walk.read_map',return_value=grid):
                with self.assertRaisesRegex(ValueError,'原始三维 PCD'):
                    map_bundle('b'*32)
