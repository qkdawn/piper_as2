#!/usr/bin/env bash
# One ROS graph and log directory per test. Requires an AS2_SCAN_TRANSPORT build.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(realpath "$1")
shift
p=$(readlink -e "$HOME/.local/share/as2-ros/lyrical/current/ros")
export LD_LIBRARY_PATH="$root/install/lib:$p/lib" AMENT_PREFIX_PATH="$root/install:$p"
export PYTHONPATH="$here/../../../onboard/perception/lidar:$root/install/lib/python3.14/site-packages:$p/lib/python3.14/site-packages"
export ROS_DOMAIN_ID=71 ROS_AUTOMATIC_DISCOVERY_RANGE=SYSTEM_DEFAULT RMW_IMPLEMENTATION=rmw_cyclonedds_cpp
export CYCLONEDDS_URI=$(python3 "$here/../../src/as2_localization/as2_localization/loopback.py" rays)
if (($# == 0)); then set -- forward lateral reverse corridor yaw gate aligned offset passage blocked; fi
for scene in "$@"; do
    export ROS_HOME=$(mktemp -d)
    unshare -Urn bash -ec 'ip link set lo up; exec "$@"' _ "$p/bin/python" "$here/pose-bench.py" "$root" "$scene"
done
