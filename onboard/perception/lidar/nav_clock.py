"""Foxy sensor bridge from device uptime to one ROS clock offset.

PointCloud2 payload stays byte-identical. Verified FAST-LIO preprocessing uses
(timestamp[i]-timestamp[0]), so changing absolute point times would lose float64
precision without changing the required scan-relative timing.
"""


class SensorClock:
    def __init__(self):
        self.offset = None

    def translate_ns(self, stamp, now_ns):
        if self.offset is None:
            self.offset = now_ns - stamp
        return stamp + self.offset

    def translate(self, sec, nanosec, now_ns):
        return divmod(self.translate_ns(sec*10**9 + nanosec, now_ns), 10**9)


def serve():
    import rclpy
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import PointCloud2,Imu
    rclpy.init();node=rclpy.create_node('as2_nav_sensor_clock')
    clock=SensorClock()
    outputs={}
    subscriptions=[]
    for key,tp,source in [('cloud',PointCloud2,'/utlidar/cloud_livox_mid360'),('imu',Imu,'/utlidar/imu_livox_mid360')]:
        topic='/as2_nav/lidar_points' if key=='cloud' else '/as2_nav/lidar_imu'
        outputs[key]=node.create_publisher(tp,topic,qos_profile_sensor_data)
        def receive(msg,key=key):
            # A scan cannot be used before an IMU time reference exists.
            # Cloud frame receipt includes accumulation latency, unlike IMU.
            if key=='cloud' and clock.offset is None:return
            stamp=msg.header.stamp
            stamp.sec,stamp.nanosec=clock.translate(stamp.sec,stamp.nanosec,node.get_clock().now().nanoseconds)
            outputs[key].publish(msg)
        subscriptions.append(node.create_subscription(tp,source,receive,qos_profile_sensor_data))
    try:rclpy.spin(node)
    finally:node.destroy_node();rclpy.shutdown()


if __name__=='__main__':serve()
