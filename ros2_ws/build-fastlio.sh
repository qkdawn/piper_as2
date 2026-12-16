#!/usr/bin/env bash
set -euo pipefail
ws="$(cd "$(dirname "$0")" && pwd)"
repo="$ws/../.cache/fast-lio-as2"
rev=2783882405484c0c852eaffc3b07b26d1fff2556
tree=e2e3f4e9d3b95a9e66b1ba83dc98d4a05ed8a3c4
src="$(mktemp -d)"
trap 'rm -rf -- "$src"' EXIT
git -C "$repo" archive "$rev" src include | tar -xC "$src"
git -C "$repo/include/ikd-Tree" archive "$tree" | tar -xC "$src/include/ikd-Tree"
# Keep replay QoS. Drain the input queue every millisecond in isolated
# replay only. Measurement times and the non-replay 10 ms timer are unchanged.
sed -i -e '/sub_pcl_pc_ = this->create_subscription/i\        const bool replay_only = std::getenv("AS2_REPLAY_ONLY") != nullptr;' \
    -e 's/rclcpp::SensorDataQoS(), standard_pcl_cbk/(replay_only ? rclcpp::QoS(5).reliable() : rclcpp::SensorDataQoS()), standard_pcl_cbk/' \
    -e 's/rclcpp::SensorDataQoS(), imu_cbk/(replay_only ? rclcpp::QoS(256).reliable() : rclcpp::SensorDataQoS()), imu_cbk/' \
    -e 's/static_cast<int64_t>(1000.0 \/ 100.0)/replay_only ? 1 : 10/' \
    "$src/src/laserMapping.cpp"
grep -q 'period_ms = std::chrono::milliseconds(replay_only ? 1 : 10)' "$src/src/laserMapping.cpp"
grep -q 'QoS(256).reliable' "$src/src/laserMapping.cpp"
grep -q 'QoS(5).reliable' "$src/src/laserMapping.cpp"

out="$ws/../.cache/ros-lab/lyrical/fastlio"
prefix="$(readlink -e "$HOME/.local/share/as2-ros/lyrical/current/ros")"
pcl="${PCL_ROOT:-/usr}"
lib="$pcl/lib/x86_64-linux-gnu"
mkdir -p "$out/lib"
export LD_LIBRARY_PATH="$lib:$prefix/lib:${LD_LIBRARY_PATH:-}"
inc=(-I"$ws/fastlio" -I"$src/include" -I"$pcl/include/pcl-1.14" -I"$pcl/include/eigen3" -I"$pcl/include" -I"$prefix/include")
for d in "$prefix"/include/*; do
    if [[ -d "$d/${d##*/}" ]]; then inc+=(-I"$d"); fi
done
"${CXX:-g++}" "$@" -std=c++20 -O1 -DNDEBUG -DMP_PROC_NUM=3 -DMP_EN -fopenmp -DROOT_DIR='"./"' \
    "${inc[@]}" "$src/src/laserMapping.cpp" "$src/src/preprocess.cpp" "$src/include/ikd-Tree/ikd_Tree.cpp" \
    -L"$lib" -lpcl_filters -lpcl_common -L"$prefix/lib" \
    -lrclcpp -lrcl -lrmw -lrosidl_runtime_c -llibstatistics_collector -ltracetools -lrcutils -lrcpputils -ltf2_ros -ltf2 \
    -l{statistics_msgs,geometry_msgs,nav_msgs,sensor_msgs,std_srvs,tf2_msgs}__rosidl_typesupport_cpp \
    -Wl,-rpath-link,"$prefix/lib" -Wl,--disable-new-dtags,-rpath,'$ORIGIN/lib' -o "$src/fastlio_mapping"
for dep in "$lib"/libpcl_{filters,common,kdtree,octree,search,sample_consensus}.so.1.14; do
    install -m 755 -C "$dep" "$out/lib/"
done
install -m 755 "$src/fastlio_mapping" "$out/fastlio_mapping.new"
mv "$out/fastlio_mapping.new" "$out/fastlio_mapping"
