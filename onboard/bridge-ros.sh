#!/usr/bin/env bash
set -eo pipefail
cd "$(dirname "$0")"
source /opt/ros/foxy/setup.bash
source ~/cyclonedds_ws/install/local_setup.bash
source ~/unitree_ros2/cyclonedds_ws/install/local_setup.bash
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp ROS_LOCALHOST_ONLY=0
case "$1" in
    read)
        export ROS_DOMAIN_ID=0
        export CYCLONEDDS_URI='<CycloneDDS><Domain><General><Interfaces><NetworkInterface address="192.168.123.18"/></Interfaces><AllowMulticast>spdp</AllowMulticast></General></Domain></CycloneDDS>'
        ;;
    mirror)
        export ROS_DOMAIN_ID=67
        export CYCLONEDDS_URI="$(cat loopback.xml)"
        ;;
    check)
        exec python3 -B -c 'import rclpy, sensor_msgs.msg, std_msgs.msg'
        ;;
    *) exit 2 ;;
esac
exec python3 -B bridge.py "$@"
