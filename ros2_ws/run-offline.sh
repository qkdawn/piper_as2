#!/usr/bin/env bash
# Run from the repository root. Use a dedicated WSL prefix, never the robot environment.
set -eo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
caller="$PWD"
lab="$root/.cache/ros-lab"
store="$HOME/.local/share/as2-ros"
export ROS_DISTRO=humble
args=()
if [[ "$1" == --lyrical ]]; then
    shift
    export ROS_DISTRO=lyrical
    args=(--lyrical)
    store="$store/lyrical"
    lab="$lab/lyrical"
fi
# Keep the benchmark clock and writable state separate from interactive sessions.
unset AS2_NAV_BENCH
domain=75
if [[ "$1" == nav-bench && "$ROS_DISTRO" == lyrical ]]; then
    domain=76
    export AS2_NAV_BENCH=1
    lab="$lab/bench"
fi
mkdir -p "$lab"
mkdir -p -m 700 "$HOME/.local/share/as2-ros"
exec 9>"$HOME/.local/share/as2-ros/domain-$domain.lock"
flock -n 9 || { echo "AS2 ROS domain $domain is already in use" >&2; exit 3; }
exec 8>"$lab/runtime.lock"
flock -n 8 || { echo 'Another isolated run is active' >&2; exit 3; }
python3 "$root/ros2_ws/prepare.py" "${args[@]}"
candidate="$(readlink -e "$store/current")"
[[ "$candidate" == "$store"/env-* ]] || exit 2
prefix="$candidate/ros"
[[ -x "$prefix/bin/python" ]] || { echo "$ROS_DISTRO prefix unavailable" >&2; exit 2; }
export HOME="$lab/runtime" TMPDIR="$lab/runtime" ROS_HOME="$lab/runtime/.ros"
export ROS_LOG_DIR="$ROS_HOME/log" ROS_DOMAIN_ID="$domain" ROS_LOCALHOST_ONLY=1
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp
# Humble's RMW selects lo itself. Lyrical needs IPv6 loopback for discovery in WSL.
interfaces=''
peer=127.0.0.1
if [[ "$ROS_DISTRO" == lyrical ]]; then
    unset ROS_LOCALHOST_ONLY ROS_STATIC_PEERS
    export ROS_AUTOMATIC_DISCOVERY_RANGE=SYSTEM_DEFAULT
    interfaces='<Transport>udp6</Transport><Interfaces><NetworkInterface name="lo"/></Interfaces>'
    peer=::1
fi
replay=''
if [[ "$ROS_DISTRO" == lyrical && ( "$1" == mission || "$1" == nav-bench || "$1" == check-patrol ) ]]; then
    # A reliable JT128 scan exceeds the loopback socket buffer. Retry a
    # missing fragment within this scan instead of after the next 100 ms tick.
    replay='<Internal><HeartbeatInterval minsched="5 ms" max="10 ms">10 ms</HeartbeatInterval></Internal>'
fi
export CYCLONEDDS_URI='<CycloneDDS><Domain><General>'"$interfaces"'<AllowMulticast>false</AllowMulticast></General><Discovery><ParticipantIndex>auto</ParticipantIndex><Peers><Peer Address="'"$peer"'"/></Peers></Discovery>'"$replay"'</Domain></CycloneDDS>'
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
export MAMBA_ROOT_PREFIX="$lab/flat"
mkdir -p "$ROS_LOG_DIR"
cd "$lab/runtime"
export PATH="$prefix/bin:$PATH" CONDA_PREFIX="$prefix" AMENT_PREFIX_PATH="$prefix"
export LD_LIBRARY_PATH="$prefix/lib"
unset PYTHONPATH
case "$1" in
    walk-grid)
        export PYTHONPATH="$root/ros2_ws/src/as2_localization"
        cd "$caller"
        exec python "$root/ros2_ws/check_walk_grid.py" "${@:2}"
        ;;
    nav-bench)
        [[ "$AS2_NAV_BENCH" == 1 ]] || exit 2
        export PYTHONPATH="$root/ros2_ws/src/as2_localization"
        exec prlimit --core=1:1 -- python -u "$root/ros2_ws/nav_bench.py" "${@:2}"
        ;;
    check-patrol)
        [[ "$ROS_DISTRO" == lyrical ]] || { echo 'Use --lyrical check-patrol' >&2; exit 2; }
        export PYTHONPATH="$root/ros2_ws/src/as2_localization"
        exec prlimit --core=1:1 -- python -u "$root/ros2_ws/check_patrol.py"
        ;;
    mission)
        # Mission uses the live Python source and the ROS prefix above, no colcon overlay.
        export PYTHONPATH="$root/ros2_ws/src/as2_localization"
        exec prlimit --core=1:1 -- python -u -m as2_localization.mission --work "$lab/runtime/arena" "${@:2}"
        ;;
    build)
        colcon --log-base log build --base-paths "$root/ros2_ws/src" --packages-select as2_localization --event-handlers console_direct+
        ;;
    mapping|localization)
        source install/local_setup.bash
        if [[ "$AS2_DEBUG" == 1 ]]; then export PYTHONPATH="$root/ros2_ws/src/as2_localization:$PYTHONPATH"; fi
        exec prlimit --core=1:1 -- python -m as2_localization.experiment "$1" --work "$lab/runtime" "${@:2}"
        ;;
    cdr)
        source install/local_setup.bash
        cd "$caller"
        exec python "$root/script/check-ros2-cdr.py" "${@:2}"
        ;;
    check)
        python -c 'import rclpy, sensor_msgs, nav2_msgs, tf2_ros, mujoco, numpy, yaml; print("ROS dependencies ready")'
        ;;
    *) echo 'Use check, build, cdr, walk-grid, mission, mapping, localization or --lyrical check-patrol/nav-bench' >&2; exit 2;;
esac
