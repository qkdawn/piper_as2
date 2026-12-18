"""Measured FAST-LIO frames for planar Nav2. Never reads simulated state.

AS2_NAV_BASE_FROM_BODY is required xyz+xyzw for the actual standing footprint
relative to the FAST-LIO IMU/body frame. No physical mounting default is assumed.
The upstream camera_init→body transform remains owned by FAST-LIO.
"""
import json
import math
import os
import numpy as np


def rigid(values):
    if len(values) != 7 or not np.isfinite(values).all():
        raise ValueError("AS2_NAV_BASE_FROM_BODY requires finite xyz and xyzw")
    x,y,z,w = values[3:]
    norm = math.sqrt(x*x+y*y+z*z+w*w)
    if not norm: raise ValueError("Invalid mounting quaternion")
    x,y,z,w = np.array([x,y,z,w])/norm
    out = np.eye(4)
    out[:3,:3] = [[1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)],
                  [2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)],
                  [2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]]
    out[:3,3] = values[:3]
    return out


def yaw(matrix):
    return math.atan2(matrix[1,0],matrix[0,0])


class Frames:
    def __init__(self, base_from_body):
        self.body_from_base = np.linalg.inv(rigid(base_from_body))
        self.reference = None
        self.last = None

    def update(self, camera_from_body, stamp, leveling=None):
        leveling = np.eye(4) if leveling is None else leveling
        base = leveling @ camera_from_body @ self.body_from_base
        first = self.reference is None
        if first:
            a = yaw(base);c,s = math.cos(a),math.sin(a)
            origin = np.eye(4)
            origin[:3,:3] = [[c,-s,0],[s,c,0],[0,0,1]]
            origin[:3,3] = base[:3,3]
            self.odom_from_level = np.linalg.inv(origin)
            self.reference = self.odom_from_level @ leveling
        actual = self.odom_from_level @ base
        pose = np.array([actual[0,3],actual[1,3],yaw(actual)])
        velocity = None
        if self.last is not None:
            time,old = self.last
            if stamp <= time: return None
            dt = (stamp-time)*1e-9
            world = (pose[:2]-old[:2])/dt
            c,s = math.cos(pose[2]),math.sin(pose[2])
            velocity = [c*world[0]+s*world[1],-s*world[0]+c*world[1],
                        math.remainder(pose[2]-old[2],math.tau)/dt]
        self.last = stamp,pose
        return pose,velocity,first


def serve():
    import rclpy
    from geometry_msgs.msg import TransformStamped
    from nav_msgs.msg import Odometry
    from rclpy.qos import qos_profile_sensor_data
    from tf2_ros import TransformBroadcaster,StaticTransformBroadcaster,Buffer,TransformListener,TransformException
    from rclpy.time import Time
    rclpy.init()
    node = rclpy.create_node("as2_nav_sensor_frames")
    configured = os.environ.get("AS2_NAV_BASE_FROM_BODY")
    if not configured:
        raise RuntimeError("Real AS2 footprint to FAST-LIO body calibration is not configured")
    frames = Frames(json.loads(configured))
    broadcaster = TransformBroadcaster(node)
    static = StaticTransformBroadcaster(node)
    output = node.create_publisher(Odometry,"/odom",10)
    buffer = Buffer()
    listener = TransformListener(buffer,node)
    def receive(msg):
        if msg.header.frame_id.lstrip('/') != 'camera_init' or msg.child_frame_id.lstrip('/') != 'body':
            node.get_logger().error("Unexpected FAST-LIO odometry frames")
            return
        p,q = msg.pose.pose.position,msg.pose.pose.orientation
        transform = rigid([p.x,p.y,p.z,q.x,q.y,q.z,q.w])
        stamp = msg.header.stamp.sec*10**9+msg.header.stamp.nanosec
        try:
            level = buffer.lookup_transform('lidar_odom','camera_init',Time()).transform
        except TransformException:
            return
        v,q = level.translation,level.rotation
        leveling = rigid([v.x,v.y,v.z,q.x,q.y,q.z,q.w])
        result = frames.update(transform,stamp,leveling)
        if result is None:return
        pose,velocity,first = result
        if first:
            # Initial reference has only yaw, so the static quaternion is planar.
            t = TransformStamped();t.header.stamp = msg.header.stamp
            t.header.frame_id,t.child_frame_id = 'odom','lidar_odom'
            t.transform.translation.x,t.transform.translation.y,t.transform.translation.z = map(float,frames.odom_from_level[:3,3])
            a = yaw(frames.odom_from_level)
            t.transform.rotation.z,t.transform.rotation.w = math.sin(a/2),math.cos(a/2)
            static.sendTransform(t)
        t = TransformStamped();t.header.stamp = msg.header.stamp
        t.header.frame_id,t.child_frame_id = 'odom','base_footprint'
        t.transform.translation.x,t.transform.translation.y = map(float,pose[:2])
        t.transform.rotation.z,t.transform.rotation.w = math.sin(pose[2]/2),math.cos(pose[2]/2)
        broadcaster.sendTransform(t)
        odom = Odometry();odom.header = t.header;odom.child_frame_id = t.child_frame_id
        odom.pose.pose.position.x,odom.pose.pose.position.y = map(float,pose[:2])
        odom.pose.pose.orientation = t.transform.rotation
        # Re-express upstream covariance in the fixed odom axes.
        rotation = frames.reference[:3,:3];basis = np.zeros((6,6))
        basis[:3,:3] = basis[3:,3:] = rotation
        odom.pose.covariance = (basis @ np.array(msg.pose.covariance).reshape(6,6) @ basis.T).reshape(-1).tolist()
        if velocity is not None:
            odom.twist.twist.linear.x,odom.twist.twist.linear.y,odom.twist.twist.angular.z = map(float,velocity)
            output.publish(odom)
    sub = node.create_subscription(Odometry,"/Odometry",receive,qos_profile_sensor_data)
    try:rclpy.spin(node)
    finally:node.destroy_node();rclpy.shutdown()


if __name__ == '__main__':serve()
