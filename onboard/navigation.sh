#!/usr/bin/env bash
# Start only the task bridge. Existing navigation launch owns map, TF and motor I/O.
set -euo pipefail
bridge_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
: "${AS2_NAV_PREFIX:?Set AS2_NAV_PREFIX to the installed Nav2 ROS prefix}"
export CONDA_PREFIX="$AS2_NAV_PREFIX"
export PATH="$AS2_NAV_PREFIX/bin:$PATH"
export LD_LIBRARY_PATH="$AS2_NAV_PREFIX/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export AMENT_PREFIX_PATH="$AS2_NAV_PREFIX${AMENT_PREFIX_PATH:+:$AMENT_PREFIX_PATH}"
exec "$AS2_NAV_PREFIX/bin/python" -Bu "$bridge_dir/navigation.py"
