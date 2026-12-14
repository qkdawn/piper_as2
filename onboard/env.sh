#!/usr/bin/env bash
# Sourced only by project commands. Never modify the login shell or system ROS settings.
set -eo pipefail
umask 077
export AS2_HOME="$HOME/as2_platform"
export ROS_LOG_DIR="$AS2_HOME/logs"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
export PYTHONDONTWRITEBYTECODE=1
source /opt/ros/foxy/setup.bash
source ~/cyclonedds_ws/install/local_setup.bash
source ~/unitree_ros2/cyclonedds_ws/install/local_setup.bash
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp ROS_DOMAIN_ID=0
export CYCLONEDDS_URI='<CycloneDDS><Domain><General><Interfaces><NetworkInterface address="192.168.123.18"/></Interfaces><AllowMulticast>spdp</AllowMulticast></General></Domain></CycloneDDS>'
ldd /opt/ros/foxy/lib/librmw_cyclonedds_cpp.so | grep -F "$HOME/cyclonedds_ws/install/cyclonedds/lib/libddsc.so" >/dev/null
test "$(basename "$(readlink -f "$HOME/cyclonedds_ws/install/cyclonedds/lib/libddsc.so.0")")" = libddsc.so.0.10.2
cd "$AS2_HOME"
ulimit -c 0
exec 8>logs/acquire.lock
flock -n 8 || { echo 'AS2 acquisition already running' >&2; exit 3; }
if [[ "$1" == task ]]; then
    exec python3 -B -c 'import sys; sys.path.insert(0,"current"); import task; task.capture(sys.argv[1])' "$2"
fi
exec python3 -B current/profile_as2.py "$@"
