"""Package and install the web navigation bridge via the pinned AS2 SSH alias."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import shutil
import sys

ROOT=Path(__file__).resolve().parents[1]
# Repository paths are grouped by responsibility. The installed release stays flat.
ONBOARD = ROOT / 'onboard'
DEFAULT_SOURCES = (
    'communication/nav_boundary.py', 'communication/as2-domain-bridge.service',
    'control/nav_drive.py',
    'perception/nav_clock.py',
    'perception/nav_jt128.py', 'perception/jt128.csv', 'perception/nav_perception.py',
    'perception/build-cmu.sh',
    'mapping/ekf.yaml', 'mapping/nav_calibration.py', 'mapping/nav_reference.py',
    'mapping/nav_localization.py', 'mapping/nav_sensors.py', 'mapping/pcd.py',
    'mapping/fastlio.yaml',
    'navigation/navigation.py', 'navigation/nav_runtime.py', 'navigation/nav_stack.py',
    'navigation/nav_launch.py', 'navigation/navigation.yaml', 'navigation/navigation.yaml.sha256',
    'navigation/configuration.json', 'navigation/navigate.xml', 'navigation/navigate-free.xml',
    'navigation/nav_diagnostics.py',
    'deployment/lyrical-env.sh', 'deployment/navigation.sh', 'deployment/navigation_frontend.sh',
    'deployment/as2-navigation.service', 'deployment/activate-navigation.sh',
    'deployment/verify-navigation.sh',
    'cmu_live',
)
DEFAULT_FILES = [Path(path).name for path in DEFAULT_SOURCES]
# Package the same Python sources used by ROS, without requiring ROS package imports on board.
SHARED_FILES=['lio_registration.py','recorded_obstacles.py','as2.py','scan_projection.py']
ROS_PACKAGE=ROOT/'ros2_ws/src/as2_localization/as2_localization'


FILTER_FILES = {'nav_self_filter.py', 'nav_joints.py', 'as2.urdf', 'base_link_from_jt128.json'}


def check_filter(names):
    if FILTER_FILES.intersection(names) and not FILTER_FILES.issubset(names):
        raise ValueError('Incomplete dynamic self-filter: '+str(sorted(FILTER_FILES.difference(names))))


def sources(inputs=None, self_filter=None):
    files = {Path(path).name: ONBOARD / path for path in DEFAULT_SOURCES}
    files.update({name:ROS_PACKAGE/name for name in SHARED_FILES})
    if inputs:
        doc=json.loads(Path(inputs).read_text(encoding='utf8'))
        if not isinstance(doc,dict):raise ValueError('Release inputs must map flat filenames to source paths')
        for name,path in doc.items():
            if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*',name):raise ValueError('Invalid release filename')
            source = Path(path).resolve()
            # Older standing profiles point straight at the previous checkout location.
            if name == 'nav_clock.py' and source == ONBOARD / 'communication/nav_clock.py' and not source.exists():
                continue
            if name in DEFAULT_FILES and source == ONBOARD / name and not source.exists():
                continue
            files[name] = source
    if self_filter:
        mount, urdf = map(Path, self_filter)
        # A standing profile can pin an older launcher and perception node.
        for path in ('perception/nav_perception.py', 'deployment/navigation_frontend.sh',
                     'perception/nav_self_filter.py', 'perception/nav_joints.py'):
            files[Path(path).name] = ONBOARD / path
        files['base_link_from_jt128.json'] = mount
        files['as2.urdf'] = urdf
    check_filter(files)
    missing=[str(path) for path in files.values() if not path.is_file()]
    if missing:raise ValueError('Missing release artifacts:\n'+'\n'.join(missing))
    if FILTER_FILES.issubset(files):
        sys.path.insert(0, str(ROOT))
        try:
            from onboard.perception.nav_self_filter import Model
            from onboard.mapping.nav_sensors import rigid
            mount = rigid(json.loads(files['base_link_from_jt128.json'].read_bytes()))
            model = Model(files['as2.urdf'], mount)
            model.poses(model.limits.mean(axis=1))
        finally:
            sys.path.pop(0)
    return files


def prepare(output,inputs=None,self_filter=None):
    files=sources(inputs,self_filter)
    checks=''.join(hashlib.sha256(path.read_bytes()).hexdigest()+'  '+name+'\n' for name,path in sorted(files.items()))
    name='nav-'+hashlib.sha256(checks.encode()).hexdigest()[:16]
    destination=Path(output)/name
    if destination.exists():
        verify(destination)
        return destination
    destination.mkdir(parents=True)
    for filename,path in files.items():shutil.copy2(path,destination/filename)
    (destination/'SHA256SUMS').write_text(checks,encoding='utf8',newline='\n')
    verify(destination)
    return destination


def verify(folder):
    folder=Path(folder)
    if not re.fullmatch(r'nav-[a-f0-9]{16}',folder.name):raise ValueError('Invalid navigation release')
    raw=(folder/'SHA256SUMS').read_bytes()
    if folder.name!='nav-'+hashlib.sha256(raw).hexdigest()[:16]:raise ValueError('Release manifest identity mismatch')
    names=set()
    for line in raw.decode().splitlines():
        digest,name=line.split('  ',1)
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*',name) or name in names:raise ValueError('Invalid manifest file')
        names.add(name)
        if hashlib.sha256((folder/name).read_bytes()).hexdigest()!=digest:raise ValueError('Artifact digest mismatch: '+name)
    if not set(DEFAULT_FILES+SHARED_FILES)<=names:
        raise ValueError('Incomplete navigation release')
    check_filter(names)
    if {p.name for p in folder.iterdir()} != names | {'SHA256SUMS'}:
        raise ValueError('Unlisted release artifact')
    return folder


def connection():
    sys.path.insert(0,str(ROOT/'script'))
    spec=importlib.util.spec_from_file_location('as2_deployment',ROOT/'script/deploy-as2.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


def deploy(folder):
    folder=verify(folder)
    remote=connection()
    name=folder.name
    remote.remote('cd ~/as2_platform\nmkdir '+name)
    checks=remote.upload(sorted(folder.iterdir()),name)
    remote.remote('cd ~/as2_platform/'+name+'\n'+checks+'\nchmod 755 cmu_live\nbash verify-navigation.sh\nbash activate-navigation.sh')


def rollback():
    connection().remote('''cd ~/as2_platform
current=$(readlink navigation-current)
[[ $current =~ ^nav-[0-9a-f]{16}$ && -d $current ]]
cd "$current"
sha256sum -c SHA256SUMS
bash activate-navigation.sh --rollback''')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    actions=parser.add_mutually_exclusive_group(required=True)
    actions.add_argument('--prepare',action='store_true')
    actions.add_argument('--deploy',action='store_true')
    actions.add_argument('--rollback',action='store_true')
    parser.add_argument('--inputs',help='JSON object mapping artifact names to existing source paths')
    parser.add_argument('--output',type=Path,default=ROOT/'.cache/navigation-releases')
    parser.add_argument('--release',type=Path,help='Previously prepared immutable release')
    parser.add_argument('--self-filter', nargs=2, metavar=('MOUNT_JSON','AS2_URDF'),
                        help='Include experimental joint filtering with base_link from JT128 (requires NumPy)')
    args=parser.parse_args()
    if args.self_filter and (args.release or args.rollback):
        parser.error('--self-filter requires preparing a new release')
    if args.rollback:return rollback()
    release=verify(args.release) if args.release else prepare(args.output,args.inputs,args.self_filter)
    print(release)
    if args.deploy:deploy(release)


if __name__=='__main__':main()
