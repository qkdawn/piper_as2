#!/bin/bash
set -eo pipefail
umask 077
source /opt/ros/foxy/setup.bash
source ~/unitree_ros2/cyclonedds_ws/install/setup.bash
export ROS_DOMAIN_ID=0 RMW_IMPLEMENTATION=rmw_cyclonedds_cpp
export CYCLONEDDS_URI='<CycloneDDS><Domain><General><Interfaces><NetworkInterface name="eth0"/></Interfaces></General></Domain></CycloneDDS>'
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
exec python3 -B "$(dirname "$0")/survey.py" "$@"
