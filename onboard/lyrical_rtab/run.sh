#!/usr/bin/env bash
set -eo pipefail
umask 077
export AS2_HOME="$HOME/as2_platform"
source "$AS2_HOME/lyrical-env.sh"
export LD_PRELOAD="$AS2_NAV_PREFIX/lib/libgomp.so.1"
release=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")
cd "$AS2_HOME"
export ROS_LOG_DIR="$AS2_HOME/logs"
ulimit -c 0
if [[ ${1:-} == --check ]]; then
    test -x lyrical-lio/fastlio_mapping
    test -r navigation-current/nav_jt128.py
    test -r navigation-current/fastlio.yaml
    test -x "$release/worker"
    "$AS2_NAV_PREFIX/bin/python" -B -c "import sys;sys.path.insert(0,sys.argv[1]);import slam,profile_as2,rtab_capture,record,replay,preview;preview.compressor()" "$release"
    exit
fi
exec "$AS2_NAV_PREFIX/bin/python" -Bu "$release/slam.py" "$@"
