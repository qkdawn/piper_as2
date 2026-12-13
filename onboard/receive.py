"""Count raw CDR packets without writing them to disk or publishing."""
import json
from copy import copy
import struct
import sys
import time

import rclpy
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Imu, PointCloud2
from profile_as2 import TOPICS

rclpy.init()
node = rclpy.create_node('as2_profile_rx', enable_rosout=False, start_parameter_services=False)
seen = {}
def receive(name, msg):
    sec, ns = struct.unpack_from('<iI', msg, 4)
    stamp = sec*10**9+ns
    now = time.monotonic()
    v = seen.setdefault(name, dict(start=stamp, first=now, last=stamp, count=0, max_gap_ms=0))
    v.update(count=v['count']+1, max_gap_ms=max(v['max_gap_ms'], (stamp-v['last'])/1e6),
             last=stamp, end=now)

for name, topic, tp, depth in [('imu',TOPICS[1],Imu,256),('cloud',TOPICS[0],PointCloud2,5)]:
    if sys.argv[1]=='imu' and name=='cloud':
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
        item['arrival_hz'] = round((item['count']-1)/max(.001,item['end']-item['first']),2)
        item['device_hz'] = round((item['count']-1)*1e9/max(1,item['last']-item['start']),2)
    print(json.dumps(seen), flush=True)
    node.destroy_node()
    if rclpy.ok():
        rclpy.shutdown()
    if len(seen) != (1 if sys.argv[1]=='imu' else 2):
        raise SystemExit(2)
