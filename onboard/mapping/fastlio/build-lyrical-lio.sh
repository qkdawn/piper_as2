#!/usr/bin/env bash
set -euo pipefail
# Run on Orin after copying this file and ros2_ws/fastlio/ under ~/as2_platform/lyrical-lio/.
# Use native PCL for PCD output instead of the offline writer stub.
cd "$HOME/as2_platform/lyrical-lio"
source ../config/navigation.env
prefix=$AS2_NAV_PREFIX
src=$HOME/as2_platform/ros2_ws/src/fast_lio
build=$(mktemp -d "$PWD/build.XXXXXXXX")
cp -R fastlio/{pcl_conversions,fast_lio} "$build/"
cd "$build"
inc=(-I"$build" -I"$src/include" -I/usr/include/pcl-1.10 -I/usr/include/eigen3 -idirafter "$prefix/include")
for d in "$prefix"/include/*; do
    if [[ -d "$d/${d##*/}" ]]; then inc+=(-I"$d"); fi
done
for file in "$src/src/preprocess.cpp" "$src/include/ikd-Tree/ikd_Tree.cpp" "$src/src/laserMapping.cpp"; do
    obj=$(basename "$file").o
    echo "Building $obj"
    g++ -std=c++17 -O1 -DNDEBUG -DMP_PROC_NUM=1 -fopenmp -DROOT_DIR='"./"' -fmax-errors=4 "${inc[@]}" -c "$file" -o "$obj"
done
g++ -fopenmp laserMapping.cpp.o preprocess.cpp.o ikd_Tree.cpp.o -L"$prefix/lib" -lpcl_io -lpcl_filters -lpcl_common \
    -lrclcpp -lrcl -lrmw -lrosidl_runtime_c -llibstatistics_collector -ltracetools -lrcutils -lrcpputils -ltf2_ros -ltf2 \
    -l{statistics_msgs,geometry_msgs,nav_msgs,sensor_msgs,std_srvs,tf2_msgs}__rosidl_typesupport_cpp \
    -Wl,-rpath-link,"$prefix/lib" -o fastlio_mapping.new
export LD_LIBRARY_PATH="$prefix/lib"
ldd -r ./fastlio_mapping.new >dependencies.log 2>&1
if grep -E "not found|undefined symbol|/opt/ros/foxy/" dependencies.log; then exit 1; fi
mv fastlio_mapping.new ../fastlio_mapping
sha256sum ../fastlio_mapping
