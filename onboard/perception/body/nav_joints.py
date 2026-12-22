"""Read-only Foxy endpoint. The inherited datagram socket goes only to perception."""
import socket
import struct
import sys
import time


def main(fd):
    import rclpy
    from rclpy.qos import qos_profile_sensor_data
    from unitree_hg.msg import LowState
    from nav_deskew import factory_mode
    from rclpy.executors import SingleThreadedExecutor, _rclpy

    class SourceExecutor(SingleThreadedExecutor):
        # Foxy's default executor discards the DDS metadata on take.
        # LowState has no header. Its tick is uptime, not factory wall time.
        def _take_subscription(self, sub):
            with sub.handle as capsule:
                taken = _rclpy.rclpy_take(capsule, sub.msg_type, sub.raw)
            if taken is not None:
                msg, info = taken
                return msg, info['source_timestamp']

    rclpy.init()
    factory = factory_mode()
    node = rclpy.create_node('as2_joint_reader', enable_rosout=False, start_parameter_services=False)
    with socket.socket(fileno=fd) as peer:
        peer.setblocking(False)
        last = None

        def receive(sample):
            nonlocal last
            msg, stamp = sample if factory else (sample, time.time_ns())
            if stamp <= 0:
                return
            if last is not None and not 0 < (msg.tick - last) % (2**32) < 2**31:
                return
            last = msg.tick
            try:
                peer.send(struct.pack('<Q12f', stamp, *(m.q for m in msg.motor_state[:12])))
            except BlockingIOError:
                pass

        node.create_subscription(LowState, '/lowstate' if factory else '/lf/lowstate',
                                 receive, qos_profile_sensor_data)
        executor = SourceExecutor() if factory else SingleThreadedExecutor()
        try:
            rclpy.spin(node, executor=executor)
        finally:
            executor.shutdown()
            node.destroy_node()


if __name__ == '__main__':
    main(int(sys.argv[1]))
