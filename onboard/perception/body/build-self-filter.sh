#!/usr/bin/env bash
# Run in an isolated build folder with a pinned upstream source checkout.
set -eo pipefail
src=${1:?robot_self_filter source directory}
g++ -O3 -std=c++17 -fPIC -shared -Wl,-z,defs -I"$src/include" \
    -I/opt/ros/foxy/include -I/usr/include/eigen3 -I/usr/include/bullet \
    "$(dirname "$0")/urdf_contains.cpp" "$src/src/bodies.cpp" "$src/src/shapes.cpp" \
    -lLinearMath -o libas2_contains.so
