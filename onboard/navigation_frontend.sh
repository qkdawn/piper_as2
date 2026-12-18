#!/usr/bin/env bash
# Original Foxy SDK/sensor environment, isolated from the Nav2 runtime libraries.
set -eo pipefail
release_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
mode=${1:?clock or lio}
unset LD_PRELOAD PYTHONPATH LD_LIBRARY_PATH AMENT_PREFIX_PATH CMAKE_PREFIX_PATH COLCON_PREFIX_PATH CONDA_PREFIX
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
source /opt/ros/foxy/setup.bash
source "$HOME/cyclonedds_ws/install/local_setup.bash"
source "$HOME/unitree_ros2/cyclonedds_ws/install/local_setup.bash"
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp
export ROS_DOMAIN_ID=${ROS_DOMAIN_ID:-0}
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
export PYTHONDONTWRITEBYTECODE=1
binary="$HOME/as2_platform/ros2_ws/install/fast_lio/lib/fast_lio/fastlio_mapping"
case "$mode" in
    clock)
        case "${AS2_NAV_SENSOR_SOURCE:-dds}" in
            dds) exec /usr/bin/python3 -Bu "$release_dir/nav_clock.py" ;;
            jt128_udp) exec /usr/bin/python3 -Bu "$release_dir/nav_jt128.py" ;;
            *) echo "Unknown AS2_NAV_SENSOR_SOURCE" >&2; exit 2 ;;
        esac
        ;;
    drive) exec /usr/bin/python3 -Bu "${AS2_NAV_DRIVER:-$release_dir/nav_drive.py}" ;;
    lio)
        test -x "$binary"
        exec "$binary" --ros-args --params-file "$release_dir/fastlio.yaml" \
            -r /lidar_points:=/as2_nav/lidar_points -r /lidar_imu:=/as2_nav/lidar_imu
        ;;
    --check)
        test -x "$binary" && test -r "$release_dir/fastlio.yaml"
        deps=$(ldd "$binary")
        if grep -q 'not found' <<<"$deps"; then echo "$deps" >&2; exit 1; fi
        /usr/bin/python3 -B -c 'import rclpy,sensor_msgs.msg'
        ;;
    *) echo 'Expected clock, lio or --check' >&2;exit 2 ;;
esac
