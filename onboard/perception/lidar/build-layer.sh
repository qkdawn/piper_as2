#!/bin/bash
# Build on AS2 with the active Lyrical prefix, outside the immutable release.
set -eu
p=${AS2_NAV_PREFIX:?source lyrical-env.sh first}
inc=()
for d in "$p"/include/*/; do
    if test -d "$d/$(basename "$d")"; then inc+=("-I$d"); fi
done
nice -n 15 g++ -std=c++2a -O2 -fPIC -shared -I"$p/include" -I"$p/include/eigen3" \
    "${inc[@]}" "$(dirname "$0")/as2_layer.cpp" -o "${1:?output libas2_layer.so}" \
    -L"$p/lib" -lnav2_costmap_2d_core -lrclcpp -lnav_msgs__rosidl_typesupport_cpp \
    -lstd_msgs__rosidl_typesupport_cpp -lclass_loader -ltf2 -ltf2_ros
