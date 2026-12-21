"""Local-only FAST-LIO smoke test. Read a bounded Foxy bag, never publish on the robot domain."""
import json
import math
import os
from pathlib import Path
import re
import signal
import sqlite3
import subprocess
import sys
import time
import uuid

import numpy as np
import rclpy
from rclpy.serialization import deserialize_message
from sensor_msgs.msg import PointCloud2, Imu
from nav_msgs.msg import Odometry
from std_srvs.srv import Trigger
from profile_as2 import TOPICS, BODY, OPTIONAL, ros_node, stamp_ns

BIN = 'ros2_ws/install/fast_lio/lib/fast_lio/fastlio_mapping'
PARAMS = str(Path(__file__).resolve().with_name("fastlio.yaml"))


def check(db, paced=False):
    streams = {name:[] for name in TOPICS}
    sql = 'SELECT m.id,t.name,t.type,m.data FROM messages m JOIN topics t ON m.topic_id=t.id ORDER BY m.id'
    for idx,key,kind,raw in db.execute(sql):
        if key in BODY or key in OPTIONAL:
            if kind != (BODY.get(key) or OPTIONAL.get(key)):
                raise ValueError('unexpected auxiliary type')
            continue  # Never replay body state or transforms to ROS.
        if key not in streams or raw[:2] != b'\x00\x01':
            raise ValueError('unexpected input')
        try:
            stamp = stamp_ns(raw)
        except ValueError as exc:
            raise ValueError('invalid clock') from exc
        rows = streams[key]
        cloud = key == TOPICS[0]
        limit = (650000000 if paced else 150000000) if cloud else 20000000
        if rows and not 0 < stamp-rows[-1][0] <= limit:
            delta = (stamp - rows[-1][0]) / 1e6
            stream = '点云' if cloud else 'IMU'
            raise ValueError(f'{stream}第 {len(rows)+1} 帧间隔 {delta:.3f} ms，要求大于 0 且不超过 {limit//1000000} ms')
        tp = PointCloud2 if cloud else Imu
        if kind!='sensor_msgs/msg/'+tp.__name__:
            raise ValueError('unexpected sensor type')
        msg = deserialize_message(raw,tp)
        if msg.header.frame_id!='hesai_lidar':
            raise ValueError('unrecognized sensor frame')
        end = stamp
        if cloud:
            fields = {f.name:f for f in msg.fields}
            if msg.is_bigendian or not msg.width or not msg.height or msg.row_step<msg.width*msg.point_step:
                raise ValueError('unsupported layout')
            for name,code in dict(x=7,y=7,z=7,intensity=7,ring=4,timestamp=8).items():
                f=fields[name]
                if f.datatype!=code or f.count!=1 or f.offset+{4:2,7:4,8:8}[code]>msg.point_step:
                    raise ValueError('unexpected '+name)
            def field(name,dtype):
                return np.ndarray((msg.height,msg.width),dtype=dtype,buffer=msg.data,
                                  offset=fields[name].offset,strides=(msg.row_step,msg.point_step)).ravel()
            stamps = field('timestamp','<f8')
            if (not np.isfinite(stamps).all() or np.any(np.diff(stamps)<0)
                    or field('ring','<u2').max()!=127 or abs(stamps[0]*1e9-stamp)>1000000
                    or not 0 < stamps[-1]-stamps[0] < .15):
                raise ValueError('not the expected 128-ring timing layout')
            end=round(stamps[-1]*1e9)
        else:
            for v in [msg.angular_velocity,msg.linear_acceleration]:
                if not all(map(math.isfinite,(v.x,v.y,v.z))):
                    raise ValueError('invalid IMU')
        rows.append((stamp,key,idx,end))
    imu=streams[TOPICS[1]]
    if len(imu)<100:
        raise ValueError('insufficient IMU')
    clouds=[r for r in streams[TOPICS[0]] if imu[0][0]<r[0] and r[3]<imu[-1][0]]
    if len(clouds)<30:
        raise ValueError('insufficient fully covered scans')
    print(json.dumps(dict(covered=len(clouds),total=len(streams[TOPICS[0]]),imu=len(imu))),flush=True)
    if paced:
        gaps = np.diff([row[0] for row in clouds])
        print(json.dumps(dict(sampled=True, over_450ms=int((gaps>450000000).sum()),
                              max_gap_ms=float(gaps.max()/1e6))),flush=True)
    return sorted(imu+clouds)


def save_map(node, saver, path):
    future = saver.call_async(Trigger.Request())
    rclpy.spin_until_future_complete(node, future, timeout_sec=30.)
    if not future.done():
        raise TimeoutError('FAST-LIO /map_save timed out')
    response = future.result()
    if not response.success:
        raise RuntimeError(response.message)
    if not path.is_file() or not path.stat().st_size:
        raise RuntimeError('FAST-LIO did not write the requested PCD')


def run(db,events,bag, *, survey=None, progress=None):
    with ros_node('as2_isolated_replay') as node:
        return replay(node, db, events, bag, survey, progress)


def spin_until(node, target):
    # Slow SQLite reads may exhaust the sensor interval. Still service
    # odometry on every publication or DDS retains only the last 100.
    while True:
        rclpy.spin_once(node, timeout_sec=max(0., target-time.monotonic()))
        if time.monotonic() >= target:
            break


def replay(node, db, events, bag, survey=None, progress=None):
    pubs={TOPICS[0]:node.create_publisher(PointCloud2,'/lidar_points',5),
          TOPICS[1]:node.create_publisher(Imu,'/lidar_imu',256)}
    poses=[]
    output = Path('maps') / (bag+'-'+uuid.uuid4().hex[:8])
    output.mkdir()
    saver = node.create_client(Trigger, '/map_save')
    def ros_time_ns(msg):
        return msg.header.stamp.sec*10**9+msg.header.stamp.nanosec
    def receive(msg):
        pos=msg.pose.pose.position
        q=msg.pose.pose.orientation
        poses.append([ros_time_ns(msg),pos.x,pos.y,pos.z,q.x,q.y,q.z,q.w])
        if survey:
            if (msg.header.frame_id,msg.child_frame_id)!=('camera_init','body'):
                raise ValueError('Unexpected FAST-LIO odometry frame')
            survey.collect(poses[-1][0],0,poses[-1])
    node.create_subscription(Odometry,'/Odometry',receive,100)
    if survey:
        from registered_survey import xyz
        from rclpy.qos import qos_profile_sensor_data
        node.create_subscription(PointCloud2,'/cloud_registered_body',
            lambda msg: survey.collect(ros_time_ns(msg),1,xyz(msg)),qos_profile_sensor_data)
    pcd = output.resolve() / 'fastlio.pcd'
    args = [BIN, '--ros-args', '--params-file', PARAMS,
            '-p', f'publish.scan_publish_en:={str(bool(survey)).lower()}', '-p', 'pcd_save.pcd_save_en:=true',
            '-p', 'pcd_save.interval:=-1', '-p', 'pcd_save.leaf_size:=0.05',
            '-p', f'map_file_path:={pcd}']
    proc=subprocess.Popen(args,
                          env=dict(os.environ,AS2_REPLAY_ONLY='1'))
    try:
        until=time.monotonic()+8
        while not all(node.count_subscribers(t) for t in ('/lidar_points','/lidar_imu')):
            if proc.poll()!=None or time.monotonic()>until:
                raise RuntimeError('FAST-LIO unavailable')
            rclpy.spin_once(node,timeout_sec=.05)
        if not saver.wait_for_service(timeout_sec=5.0):
            raise RuntimeError('FAST-LIO /map_save unavailable')
        start=time.monotonic()+.3
        for stamp,key,idx,_ in events:
            raw=db.execute('SELECT data FROM messages WHERE id=?',(idx,)).fetchone()[0]
            target=start+(stamp-events[0][0])*1e-9
            spin_until(node, target)
            pubs[key].publish(raw)
        until=time.monotonic()+1.0
        while time.monotonic()<until:
            rclpy.spin_once(node,timeout_sec=.05)
        if not poses or not np.isfinite(poses).all() or proc.poll()!=None:
            raise RuntimeError('no usable odometry')
        save_map(node, saver, pcd)
        if survey:
            pcd.rename(output/'fastlio-original.pcd')
            poses = survey.finish(output, poses, progress)
        result=dict(odom=len(poses),last_xyz=poses[-1][1:4],calibrated=False,
                    output=str(output), scans=sum(key==TOPICS[0] for _,key,_,_ in events))
        if survey:
            result.update(algorithm=survey.graph.algorithm,cleanup=survey.graph.cleanup)
        result["alignment"] = survey.alignment
            if survey.graph.mem.camera:
                camera = survey.graph.mem.camera
                result["visual"] = dict(calibration=camera.doc, stats=survey.graph.mem.stats, clock=camera.clock)
                if camera.doc.get("calibrate_camera"):
                    result["visual"]["initial"] = camera.initial
        (output/'poses.json').write_text(json.dumps(dict(**result,job=bag,poses=poses)))
        print(json.dumps(result),flush=True)
        return result
    finally:
        if proc.poll() is None:
            proc.send_signal(signal.SIGINT)
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


if __name__=='__main__':
    if (os.environ.get('ROS_DOMAIN_ID')!='74' or os.environ.get('ROS_LOCALHOST_ONLY')!='0'
            or 'name="lo"' not in os.environ.get('CYCLONEDDS_URI','')):
        raise SystemExit('requires isolated loopback domain 74')
    name=sys.argv[1]
    if not re.fullmatch('(?:record|paced|paced-body|body)-[0-9a-f]{12}',name):
        raise SystemExit('unexpected bag name')
    folder=Path('recordings')/name
    if not (folder/'metadata.yaml').is_file():
        raise SystemExit('incomplete recording')
    file,=folder.glob('*.db3')
    with sqlite3.connect(file.resolve().as_uri()+'?mode=ro&immutable=1',uri=True) as db:
        run(db,check(db, name.startswith(('paced-', 'body-'))),name)
