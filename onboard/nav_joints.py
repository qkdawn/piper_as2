"""Read-only Foxy endpoint. The inherited datagram socket goes only to perception."""
import socket
import struct
import sys
import time


def main(fd):
    import rclpy
    from rclpy.qos import qos_profile_sensor_data
    from unitree_hg.msg import LowState

    rclpy.init()
    node = rclpy.create_node('as2_joint_reader', enable_rosout=False, start_parameter_services=False)
    with socket.socket(fileno=fd) as peer:
        peer.setblocking(False)
        last = None

        def receive(msg):
            nonlocal last
            stamp = time.time_ns()
            if last is not None and not 0 < (msg.tick - last) % (2**32) < 2**31:
                return
            last = msg.tick
            try:
                peer.send(struct.pack('<Q12f', stamp, *(m.q for m in msg.motor_state[:12])))
            except BlockingIOError:
                pass

        node.create_subscription(LowState, '/lf/lowstate', receive, qos_profile_sensor_data)
        try:
            rclpy.spin(node)
        finally:
            node.destroy_node()


if __name__ == '__main__':
    main(int(sys.argv[1]))
