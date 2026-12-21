"""Roundtrip the passive display frames without DDS or WebRTC."""
import base64
import random
import sys
import unittest
from unittest.mock import patch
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

    @patch("navigation.mission.navigation_live.monotonic")
    def test_interleaved_views_keep_sample_age_and_never_renew_status(self, clock):
        sent = []
        client = NavigationSession(NS(is_connected=True, subscribe=lambda *args: None,
                                      publish=lambda *args: sent.append(args)))

        def begin(t, name, map_id="A"):
            clock.return_value = t
            packets = []
            view = dict(cloud=dict(data=name, age=.1))
            Patrol.report(NS(snapshot=lambda:dict(epoch="one", mapId=map_id, localView=view),
                             send=packets.append))
            client.receive(dict(data=packets[0]))
            return dict(data=packets[1])

        first = begin(1, "first")
        second = begin(1.3, "second")
        client.receive(first)
        self.assertAlmostEqual(client.snapshot()["localView"]["cloud"]["age"], .4)
        late = begin(1.5, "late")
        client.receive(second)
        latest = begin(1.6, "latest")
        self.assertEqual(client.snapshot()["localView"]["cloud"]["data"], "second")
        client.receive(latest)
        clock.return_value = 1.8
        client.receive(late)
        self.assertEqual(client.snapshot()["localView"]["cloud"]["data"], "latest")
        self.assertAlmostEqual(client.snapshot()["age"], .2)
        client.action(dict(op="status"), follow=True)
        client.action(dict(op="status"), follow=True)
        self.assertEqual(len(sent), 1)
        clock.return_value = 3.7
        self.assertNotIn("cloud", client.snapshot()["localView"])
        old = begin(4, "old")
        begin(4.1, "new", "B")
        client.receive(old)
        self.assertNotIn("cloud", client.snapshot()["localView"])
