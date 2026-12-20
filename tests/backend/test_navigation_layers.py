"""Roundtrip the passive display frames without DDS or WebRTC."""
import base64
import random
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'backend'))
from navigation.mission.navigation_live import NavigationSession
from onboard.navigation.mission.navigation import Patrol


class LayerTransportTests(unittest.TestCase):
    def test_out_of_order_missing_and_late_fragments(self):
        receiver = NavigationSession(NS(is_connected=True, subscribe=lambda *args: None))
        sent = []
        data = base64.b64encode(random.Random(123).randbytes(36000)).decode()
        layers = dict(planner='SCAN',cloud=dict(data=data,age=.1,format='delta16cm'))
        bridge = NS(snapshot=lambda:dict(epoch="test",localView=dict(layers)),send=sent.append)
        Patrol.report(bridge)
        self.assertGreater(len(sent),3)
        self.assertTrue(sent[0].startswith('AS2NAV '))
        self.assertLess(max(map(len,sent)), 12500)
        def receive(text):
            receiver.receive({'data':{'data':text}})
        receive(sent[0])
        received = receiver.received
        for part in reversed(sent[2:]):
            receive(part)
        self.assertNotIn('cloud',receiver.snapshot()['localView'])
        receive(sent[1])
        self.assertEqual(receiver.snapshot()['localView'],layers)
        self.assertEqual(received,receiver.received)
        receive('AS2NAV {"epoch":"other","localView":{}}')
        for part in sent[1:]:
            receive(part)
        self.assertEqual(receiver.snapshot()['localView'],{})
