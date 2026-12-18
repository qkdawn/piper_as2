"""Freeze measured gravity alignment, using the existing FAST-LIO adapter math.

No robot base frame or physical mounting is assumed. The existing estimator owns
camera_init→body; this node only attaches its gravity-leveled reference.
"""
import math
import numpy as np


def gravity_frame(acceleration):
    """Level camera_init with stationary accelerometer samples, preserving zero heading."""
    up = acceleration / np.linalg.norm(acceleration)
    left = np.cross(up, [1., 0., 0.])
    left /= np.linalg.norm(left)
    frame = np.eye(4)
    frame[:3, :3] = [np.cross(left, up), left, up]
    return frame


def quaternion(rotation):
    """Convert a proper rotation matrix to ROS xyzw without a dynamics dependency."""
    r = np.asarray(rotation)[:3,:3]
    trace = np.trace(r)
    if trace > 0:
        scale = math.sqrt(trace+1.)*2
        q = np.array([(r[2,1]-r[1,2])/scale,(r[0,2]-r[2,0])/scale,
                      (r[1,0]-r[0,1])/scale,.25*scale])
    else:
        i = int(np.argmax(np.diag(r)));j=(i+1)%3;k=(j+1)%3
        scale = math.sqrt(1.+r[i,i]-r[j,j]-r[k,k])*2
        q = np.empty(4)
        q[i] = .25*scale
        q[j] = (r[j,i]+r[i,j])/scale
        q[k] = (r[k,i]+r[i,k])/scale
        q[3] = (r[k,j]-r[j,k])/scale
    return q/np.linalg.norm(q)


class Reference:
    def __init__(self):
        self.acceleration = np.zeros(3)
        self.samples = 0
        self.matrix = None
    def imu(self, acceleration):
        if self.matrix is None:
            self.acceleration += acceleration
            self.samples += 1
    def freeze(self):
        if self.matrix is not None:return self.matrix
        if not self.samples:return None
        frame = gravity_frame(self.acceleration/self.samples)
        if not np.isfinite(frame).all():
            raise ValueError('Measured gravity cannot define the level reference')
        self.matrix = frame
        return frame


def serve():
    import rclpy
    from rclpy.qos import QoSProfile,DurabilityPolicy,qos_profile_sensor_data
    from geometry_msgs.msg import TransformStamped
    from sensor_msgs.msg import Imu
    from nav_msgs.msg import Odometry
    from std_msgs.msg import Float64MultiArray
    from tf2_ros import StaticTransformBroadcaster
    rclpy.init();node=rclpy.create_node('as2_nav_gravity_reference')
    reference=Reference()
    broadcaster=StaticTransformBroadcaster(node)
    output=node.create_publisher(Float64MultiArray,'/as2_nav/leveling',
        QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL))
    def imu(msg):
        v=msg.linear_acceleration
        reference.imu(np.array([v.x,v.y,v.z]))
    def odometry(msg):
        if reference.matrix is not None:return
        if msg.header.frame_id.lstrip('/') != 'camera_init' or msg.child_frame_id.lstrip('/') != 'body':return
        frame=reference.freeze()
        if frame is None:return
        t=TransformStamped();t.header.stamp=msg.header.stamp
        t.header.frame_id,t.child_frame_id='lidar_odom','camera_init'
        q=quaternion(frame)
        t.transform.rotation.x,t.transform.rotation.y,t.transform.rotation.z,t.transform.rotation.w=map(float,q)
        broadcaster.sendTransform(t)
        output.publish(Float64MultiArray(data=frame.reshape(-1).tolist()))
    subs=[node.create_subscription(Imu,'/as2_nav/lidar_imu',imu,qos_profile_sensor_data),
          node.create_subscription(Odometry,'/Odometry',odometry,qos_profile_sensor_data)]
    try:rclpy.spin(node)
    finally:node.destroy_node();rclpy.shutdown()


if __name__=='__main__':serve()
