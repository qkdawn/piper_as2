#!/usr/bin/env bash
# Source only in project-owned Lyrical processes. No changes to the login shell.
if [[ -z ${AS2_NAV_PREFIX:-} ]]; then
    source "$HOME/as2_platform/config/navigation.env"
fi
export AS2_NAV_SENSOR_SOURCE AS2_NAV_PREFIX CONDA_PREFIX="$AS2_NAV_PREFIX"
export ROS_DOMAIN_ID="${AS2_LAB_DOMAIN:-94}" RMW_IMPLEMENTATION=rmw_cyclonedds_cpp
[[ $ROS_DOMAIN_ID =~ ^[1-9][0-9]*$ ]] || { echo "Expected a private ROS domain" >&2; return 1; }
unset ROS_LOCALHOST_ONLY ROS_AUTOMATIC_DISCOVERY_RANGE ROS_STATIC_PEERS PYTHONPATH
export CYCLONEDDS_URI='<CycloneDDS><Domain><General><Interfaces><NetworkInterface name="lo"/></Interfaces><AllowMulticast>false</AllowMulticast></General><Discovery><ParticipantIndex>auto</ParticipantIndex><MaxAutoParticipantIndex>64</MaxAutoParticipantIndex><Peers><Peer Address="127.0.0.1"/></Peers></Discovery></Domain></CycloneDDS>'
export PATH="$AS2_NAV_PREFIX/bin:$PATH"
export LD_LIBRARY_PATH="$AS2_NAV_PREFIX/lib" AMENT_PREFIX_PATH="$AS2_NAV_PREFIX"
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
