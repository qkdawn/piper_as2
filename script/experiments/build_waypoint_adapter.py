"""Build an experimental Nav2 1.5.2 executor outside the installed prefix.

Only adds per-station behavior_tree metadata. Upstream Apache-2.0 source and
license remain in the build directory. Does not activate or deploy the binary.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import re
import urllib.request


def main():
    root = Path(__file__).resolve().parents[2]
    prefix = Path(os.environ['CONDA_PREFIX']).resolve()
    manifest = (prefix/'share/nav2_waypoint_follower/package.xml').read_text()
    if '<version>1.5.2</version>' not in manifest:
        raise RuntimeError('this patch is pinned to Nav2 1.5.2')
    cache = root/'.cache/ros-lab/lyrical'
    cache.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix='waypoint-adapter-', dir=cache))
    base = 'https://raw.githubusercontent.com/ros-navigation/navigation2/1.5.2/'
    for name, sha in (
        ('waypoint_follower.cpp', '8aa1ee2ba12c9f1f864a17b0122413166d5799b57b38c76df47270bee84c59b2'),
        ('main.cpp', 'eee3ac48ceee17f1294d015b8389c57a8704077c0da58a69ed4efc86e452e7f6')):
        data = urllib.request.urlopen(base+'nav2_waypoint_follower/src/'+name, timeout=30).read()
        if hashlib.sha256(data).hexdigest() != sha:
            raise RuntimeError('upstream source hash mismatch: '+name)
        (directory/name).write_bytes(data)
    (directory/'LICENSE').write_bytes(urllib.request.urlopen(base+'LICENSE', timeout=30).read())
    subprocess.run(['patch', '--batch', '-p1', '-i', str(root/'ros2_ws/waypoint-behavior-trees.patch')],
                   cwd=directory, check=True)
    # The runtime prefix omits nav2_common's CMake package. Compile against its
    # installed headers and link the installed core's exact direct dependencies.
    includes = ['-I'+str(prefix/'include')]
    includes += ['-I'+str(p) for p in (prefix/'include').iterdir() if (p/p.name).is_dir()]
    core = prefix/'lib/libwaypoint_follower_core.so'
    dynamic = subprocess.check_output(['readelf', '-d', str(core)], text=True)
    needed = re.findall(r'\(NEEDED\).*\[(.*?)\]', dynamic)
    output = directory/'as2_waypoint_adapter'
    subprocess.run([os.environ.get('CXX', 'g++'), '-std=c++20', '-O1', '-pthread', *includes,
                    str(directory/'main.cpp'), str(directory/'waypoint_follower.cpp'),
                    '-L'+str(prefix/'lib'), '-Wl,-rpath,'+str(prefix/'lib'),
                    '-lwaypoint_follower_core', *['-l:'+name for name in needed],
                    '-o', str(output)], check=True)
    (directory/'build.json').write_text(json.dumps(dict(nav2_version='1.5.2',
        ros_prefix=str(prefix), source_base=base,
        patch_sha256=hashlib.sha256((root/'ros2_ws/waypoint-behavior-trees.patch').read_bytes()).hexdigest(),
        binary_sha256=hashlib.sha256(output.read_bytes()).hexdigest()), indent=2))
    print(output, flush=True)


if __name__ == '__main__':
    main()
