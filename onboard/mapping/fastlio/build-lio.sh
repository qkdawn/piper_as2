#!/usr/bin/env bash
# Unprivileged, offline build of the pinned Hesai sources on the AS2.
set -eo pipefail
umask 077
cd "$HOME/as2_platform"
exec 9>logs/build.lock
flock -n 9 || exit 3
exec 8>logs/acquire.lock
flock -n 8 || exit 3
source /opt/ros/foxy/setup.bash
export MAKEFLAGS=-j1 CMAKE_BUILD_PARALLEL_LEVEL=1 OPENBLAS_NUM_THREADS=1
cd ros2_ws
# The upstream sources include pcl_conversions and tf2_ros directly, not pcl_ros.
if grep -q '^find_package(pcl_ros REQUIRED)' src/fast_lio/CMakeLists.txt; then
    sed -i -e 's/pcl_ros/tf2_ros/g' -e 's/ -O3 / -O1 /g' src/fast_lio/CMakeLists.txt
fi
if grep -q 'COMPONENTS common io)' src/fast_lio/CMakeLists.txt; then
    sed -i 's/COMPONENTS common io)/COMPONENTS common io filters)/' src/fast_lio/CMakeLists.txt
fi
# Foxy checks the exact callback signature. Leave the request unused.
if grep -q 'Trigger::Request::ConstSharedPtr' src/fast_lio/src/laserMapping.cpp; then
    sed -i 's/Trigger::Request::ConstSharedPtr/Trigger::Request::SharedPtr/g' src/fast_lio/src/laserMapping.cpp
fi
# In isolated replay, retain missing fragments for retransmission. Preserve
# the upstream live sensor QoS for every other invocation.
if ! grep -q AS2_REPLAY_ONLY src/fast_lio/src/laserMapping.cpp; then
    sed -i -e '/sub_pcl_pc_ = this->create_subscription/i\        const bool replay_only = std::getenv("AS2_REPLAY_ONLY") != nullptr;' \
        -e 's/rclcpp::SensorDataQoS(), standard_pcl_cbk/(replay_only ? rclcpp::QoS(5).reliable() : rclcpp::SensorDataQoS()), standard_pcl_cbk/' \
        -e 's/rclcpp::SensorDataQoS(), imu_cbk/(replay_only ? rclcpp::QoS(256).reliable() : rclcpp::SensorDataQoS()), imu_cbk/' \
        src/fast_lio/src/laserMapping.cpp
fi
ulimit -c 0
ulimit -v 4700000
exec nice -n 12 colcon build --executor sequential --packages-select fast_lio --cmake-args -DCMAKE_BUILD_TYPE=Release '-DCMAKE_CXX_FLAGS_RELEASE=-O1 -DNDEBUG -g0' -DBUILD_TESTING=OFF
