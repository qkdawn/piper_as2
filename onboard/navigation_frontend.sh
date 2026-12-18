#!/usr/bin/env bash
# Only the vendor endpoint joins the factory domain.
set -eo pipefail
release_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
mode=${1:?clock or lio}
if [[ $mode == vendor ]]; then
    unset CYCLONEDDS_URI ROS_DISTRO LD_PRELOAD PYTHONPATH LD_LIBRARY_PATH AMENT_PREFIX_PATH CMAKE_PREFIX_PATH COLCON_PREFIX_PATH CONDA_PREFIX
    export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
    source /opt/ros/foxy/setup.bash
    source "$HOME/cyclonedds_ws/install/local_setup.bash"
    source "$HOME/unitree_ros2/cyclonedds_ws/install/local_setup.bash"
    export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp
    export ROS_DOMAIN_ID=0
    export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
    export PYTHONDONTWRITEBYTECODE=1
    export CYCLONEDDS_URI='<CycloneDDS><Domain><General><Interfaces><NetworkInterface address="192.168.123.18"/></Interfaces><AllowMulticast>spdp</AllowMulticast></General></Domain></CycloneDDS>'
    exec /usr/bin/python3 -Bu "$release_dir/nav_boundary.py" "$2" "$3"
fi
source "$release_dir/lyrical-env.sh"
binary="$HOME/as2_platform/lyrical-lio/fastlio_mapping"
case "$mode" in
    clock)
        [[ $AS2_NAV_SENSOR_SOURCE == jt128_udp ]] || { echo 'This Lyrical release requires JT128 UDP' >&2; exit 2; }
        exec "$AS2_NAV_PREFIX/bin/python" -Bu "$release_dir/nav_jt128.py" ;;
    drive) exec "$AS2_NAV_PREFIX/bin/python" -Bu "${AS2_NAV_DRIVER:-$release_dir/nav_drive.py}" ;;
    uslam) exec "$AS2_NAV_PREFIX/bin/python" -Bu "$release_dir/nav_boundary.py" uslam ;;
    lio)
        test -x "$binary"
        exec "$binary" --ros-args --params-file "$release_dir/fastlio.yaml" \
            -r /lidar_points:=/as2_nav/lidar_points -r /lidar_imu:=/as2_nav/lidar_imu
        ;;
    --check)
        test -x "$binary" && test -r "$release_dir/fastlio.yaml" || exit 1
        deps=$(ldd "$binary")
        if grep -q 'not found' <<<"$deps"; then echo "$deps" >&2; exit 1; fi
        test "$AS2_NAV_SENSOR_SOURCE" = jt128_udp
        "$AS2_NAV_PREFIX/bin/python" -B -c 'import rclpy,sensor_msgs.msg'
        ;;
    *) echo 'Expected clock, lio or --check' >&2;exit 2 ;;
esac
