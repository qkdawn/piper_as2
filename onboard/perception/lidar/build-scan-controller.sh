#!/bin/bash
# Compile beside the matching AS2 layer in the native Nav2 prefix.
set -eu
p=${AS2_NAV_PREFIX:?source lyrical-env.sh first}
out=${1:?directory containing libas2_layer.so}
inc=()
for d in "$p"/include/*/; do
    if test -d "$d/$(basename "$d")"; then inc+=("-I$d"); fi
done
nice -n 15 g++ -std=c++2a -O1 -fPIC -shared -I"$p/include" -I"$p/include/eigen3" \
    "${inc[@]}" "$(dirname "$0")/as2_scan.cpp" -o "$out/libas2_scan.so" \
    -L"$out" -las2_layer -Wl,-rpath,'$ORIGIN' -L"$p/lib" -lnav2_costmap_2d_core \
    -lrclcpp -lnav_msgs__rosidl_typesupport_cpp -lstd_msgs__rosidl_typesupport_cpp \
    -lgeometry_msgs__rosidl_typesupport_cpp -lclass_loader -ltf2 -ltf2_ros
