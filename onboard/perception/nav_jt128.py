"""AS2 JT128 broadcast -> local FAST-LIO inputs. No DDS cloud subscription.

This unit's UDP 1.4 packets contain two 128-channel blocks and the IMU.
See docs/as2-sensors/jt128-udp.md for measured alignment and limitations.
"""
from pathlib import Path
import array
import calendar
import math
import socket
import struct

import numpy as np

POINT = np.dtype([('x','<f4'),('y','<f4'),('z','<f4'),('intensity','<f4'),
                  ('ring','<u2'),('timestamp','<f8')])
HEADER = bytes.fromhex('eeff01048900800200040123')
TAIL = struct.Struct('<6BIBIhHHI6h')


def sensor_us(tail):
    year, month, day, hour, minute, second, us = tail[:7]
    # JT128 encodes uptime as a UTC calendar date starting at 1970-01-01.
    return calendar.timegm((1900+year, month, day, hour, minute, second))*1000000 + us


def inertial(tail):
    acc = tail[10]*1e-6*9.80665
    gyro = math.radians(tail[11]*1e-5)
    x,y,z,gx,gy,gz = tail[-6:]
    return (y*acc,-x*acc,z*acc,gy*gyro,-gx*gyro,gz*gyro)


class Decoder:
    def __init__(self):
        table = np.loadtxt(Path(__file__).with_name('jt128.csv'),delimiter=',',skiprows=1)
        if table.shape != (128,4) or not np.array_equal(table[:,0],np.arange(128)):
            raise ValueError('Invalid JT128 calibration')
        el,az = np.deg2rad(table[:,1:3]).T
        self.fire = table[:,3]*1e-6
        self.order = np.argsort(self.fire)
        self.sin_el,self.cos_el,self.az = np.sin(el),np.cos(el),az
        self.packets = []
        self.times = []
        self.last_seq = self.last_imu = self.last_az = None
        self.gaps = self.frames = self.samples = 0
        self.aligned = False

    def project(self):
        data = b''.join(self.packets)
        size = len(self.packets)
        az = np.ndarray((size,2),'<u2',data,12,(1100,514))
        dist = np.ndarray((size,2,128),'<u2',data,14,(1100,514,4))
        strength = np.ndarray(dist.shape,'u1',data,16,dist.strides)
        j,b,k = np.nonzero(dist[:,:,self.order])
        ring = self.order[k]
        a = np.deg2rad(az[j,b]*.01)+self.az[ring]
        radius = dist[j,b,ring]*.004
        xy = radius*self.cos_el[ring]
        out = np.empty(len(j),POINT)
        out['x'],out['y'],out['z'] = xy*np.sin(a),xy*np.cos(a),radius*self.sin_el[ring]
        out['intensity'],out['ring'] = strength[j,b,ring],ring
        out['timestamp'] = np.asarray(self.times)[j]*1e-6 + b/9000. + self.fire[ring]
        return out

    def push(self, data):
        if len(data)!=1100 or not data.startswith(HEADER):
            raise ValueError('Unexpected JT128 UDP layout')
        tail = TAIL.unpack_from(data,1059)
        seq, us = tail[8],sensor_us(tail)
        az = struct.unpack_from('<H',data,12)[0]
        contiguous = self.last_seq is not None and seq == ((self.last_seq+1)&0xffffffff)
        if self.last_seq is not None and not contiguous:
            self.aligned = False
            self.gaps += 1
            self.packets.clear()
            self.times.clear()
        self.last_seq = seq
        scan = imu = None
        if self.last_az is not None and az < self.last_az:
            # A full revolution is bounded by two encoder wraps. Its packet
            # count can change with spin rate. Never join across a sequence gap.
            if self.aligned:
                scan = self.project()
                self.frames += 1
            self.packets.clear()
            self.times.clear()
            self.aligned = contiguous
        self.last_az = az
        self.packets.append(data)
        self.times.append(us)
        if tail[-6:] != self.last_imu:
            self.last_imu = tail[-6:]
            self.samples += 1
            imu = inertial(tail)
        return us,imu,scan


def serve():
    import rclpy
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import Imu,PointCloud2,PointField
    rclpy.init()
    node = rclpy.create_node('as2_jt128')
    cloud = node.create_publisher(PointCloud2,'/as2_nav/lidar_points',qos_profile_sensor_data)
    imu = node.create_publisher(Imu,'/as2_nav/lidar_imu',qos_profile_sensor_data)
    fields = [PointField(name=k,offset=POINT.fields[k][1],datatype=t,count=1)
              for k,t in zip(POINT.names,[7,7,7,7,4,8])]
    decoder = Decoder()
    offset = None
    def stamp(msg,ns):
        msg.header.frame_id = 'utlidar_lidar'
        msg.header.stamp.sec,msg.header.stamp.nanosec = divmod(int(ns+offset),10**9)
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        sock.bind(('192.168.123.255',2368))
        sock.settimeout(.5)
        try:
            while rclpy.ok():
                try:data,peer = sock.recvfrom(2048)
                except socket.timeout:continue
                if peer[0]!='192.168.123.161':continue
                us,v,points = decoder.push(data)
                if offset is None:offset = node.get_clock().now().nanoseconds-us*1000
                if v is not None:
                    m = Imu()
                    m.orientation_covariance[0] = -1.
                    stamp(m,us*1000)
                    m.linear_acceleration.x,m.linear_acceleration.y,m.linear_acceleration.z = v[:3]
                    m.angular_velocity.x,m.angular_velocity.y,m.angular_velocity.z = v[3:]
                    imu.publish(m)
                if points is not None and len(points):
                    m = PointCloud2(height=1,width=len(points),fields=fields,point_step=26,
                                    row_step=points.nbytes,is_dense=True)
                    stamp(m,round(points['timestamp'][0]*1e9))
                    m.data = array.array('B',points.tobytes())
                    cloud.publish(m)
                    if decoder.frames%100==0:
                        print('JT128 scans=%d imu=%d gaps=%d'%(decoder.frames,decoder.samples,decoder.gaps))
        finally:
            node.destroy_node()
            if rclpy.ok():rclpy.shutdown()


if __name__=='__main__':serve()
