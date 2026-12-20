#!/usr/bin/env bash
# Send over the pinned SSH connection. Inspect file paths only, without launching ROS.
set -eu
python3 -B - <<'PY'
import os
from pathlib import Path
import re

home = Path.home()
for path in (home/'unitree_ros2', home/'as2_platform/config', home/'ros2_ws',
             home/'unitree', Path('/opt/unitree'), Path('/etc/unitree'), Path('/opt/ros/foxy/share')):
    if not path.is_dir():
        continue
    print('Checking', path)
    for parent, dirs, files in os.walk(path):
        dirs[:] = [d for d in dirs if d not in {'.git', 'build', 'log', 'logs', 'recordings'}]
        for name in files:
            f = Path(parent)/name
            if name in {'LowState.msg', 'SportModeState.msg', 'TFMessage.msg'}:
                print('interface', f)
            if f.suffix.lower() not in {'.urdf','.xacro','.yaml','.yml','.xml','.launch','.json','.py'}:
                continue
            try:
                if f.is_symlink() or not f.is_file() or f.stat().st_size > 2_000_000:
                    continue
                text = f.read_text(errors='ignore').lower()
                if re.search(r'hesai|lidar|jt128|extrinsic', text) and re.search(
                        r'base_link|base_footprint|base_to|lidar_to_base|static_transform_publisher|extrinsic', text):
                    print('candidate', f)
            except OSError:
                continue
PY
