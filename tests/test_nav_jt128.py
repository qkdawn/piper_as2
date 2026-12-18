"""Packet and timing contracts for the AS2 JT128 navigation input."""
from pathlib import Path
import struct
import sys
import unittest

import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'onboard'))
from nav_jt128 import Decoder, HEADER, TAIL


def packet(seq):
    buf = bytearray(1100)
    buf[:12] = HEADER
    for block in range(2):
        struct.pack_into('<H',buf,12+514*block,4+(seq%450)*80+40*block)
        struct.pack_into('<HB',buf,14+514*block+4*23,911,7)
    sec,us = divmod(round(seq*1e6/4500),1000000)
    TAIL.pack_into(buf,1059,70,1,1,0,0,sec,us,66,seq,0,122,3049,0,-8070,-600,-900,1,2,3)
    return bytes(buf)


class BroadcastTests(unittest.TestCase):
    def test_scan_order_units_and_embedded_imu(self):
        d = Decoder()
        _,v,_ = d.push(packet(0))
        np.testing.assert_allclose(v[:3],np.array([-600,8070,-900])*.000122*9.80665)
        np.testing.assert_allclose(v[3:],np.deg2rad(np.array([2,-1,3])*.03049))
        for j in range(1,901):
            us,v,scan = d.push(packet(j))
        self.assertEqual((us,v,d.frames,d.gaps),(200000,None,1,0))
        self.assertEqual((len(scan),scan.itemsize),(900,26))
        self.assertTrue(np.all(np.diff(scan['timestamp'])>0))
        self.assertEqual(scan['ring'][0],23)
        self.assertEqual(scan['intensity'][0],7)
        self.assertAlmostEqual(np.linalg.norm([scan[k][0] for k in 'xyz']),3.644,places=5)
        self.assertAlmostEqual(np.degrees(np.arctan2(scan['x'][0],scan['y'][0])),79.8833,places=3)

    def test_complete_turn_with_variable_packet_count(self):
        d = Decoder()
        for j in range(899):
            d.push(packet(j))
        data = bytearray(packet(900))
        struct.pack_into('<I',data,1070,899)
        self.assertEqual(len(d.push(data)[2]),898)
        self.assertEqual(d.gaps,0)

    def test_missing_packet_never_stitches_revolutions(self):
        d = Decoder()
        emitted = []
        for j in range(901):
            if j!=126 and d.push(packet(j))[2] is not None:
                emitted.append(j)
        self.assertEqual((emitted,d.gaps),([900],1))
        with self.assertRaises(ValueError):
            d.push(packet(901)[:-1])
