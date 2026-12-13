"""Count raw CDR packets without writing them to disk or publishing."""
import json
from copy import copy
import struct
import sys
import time

import rclpy
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Imu, PointCloud2
from profile_as2 import TOPICS, observe, finish_stream, ros_node

seen = {}
def receive(name, msg):
    sec, ns = struct.unpack_from('<iI', msg, 4)
    stamp = sec*10**9+ns
    observe(seen, name, stamp, time.monotonic_ns(), len(msg))

with ros_node('as2_profile_rx') as node:
    for name, topic, tp, depth in [('imu',TOPICS[1],Imu,256),('cloud',TOPICS[0],PointCloud2,5)]:
        if sys.argv[1] not in ('pair', name):
            continue
        qos = copy(qos_profile_sensor_data)
        qos.depth = depth
        node.create_subscription(tp, topic, lambda msg,k=name:receive(k,msg), qos, raw=True)
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        for item in seen.values():
            finish_stream(item)
        print(json.dumps(seen), flush=True)
        if len(seen) != (2 if sys.argv[1]=='pair' else 1) or any(v['count'] < 2 for v in seen.values()):
            raise SystemExit(2)
