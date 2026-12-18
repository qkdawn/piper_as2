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
DEFAULT_FILES=['lyrical-env.sh','nav_boundary.py','as2-domain-bridge.service','ekf.yaml','navigation.py','navigation.sh','navigation_frontend.sh','as2-navigation.service',
 'nav_runtime.py','nav_calibration.py','nav_reference.py','nav_stack.py','nav_launch.py','nav_localization.py','nav_sensors.py','nav_clock.py','nav_jt128.py','jt128.csv',
 'pcd.py','navigation.yaml','navigation.yaml.sha256','fastlio.yaml','configuration.json',
 'activate-navigation.sh','verify-navigation.sh','nav_perception.py','scan_projection.py',
 'navigate.xml','navigate-free.xml','nav_drive.py','navigation.provenance.json','build-cmu.sh','cmu_live']
BASELINE=ROOT/'ros2_ws/src/as2_localization/as2_localization'


def sources(inputs=None):
    files={name:ROOT/'onboard'/name for name in DEFAULT_FILES}
    files.update({name:BASELINE/name for name in ['lio_registration.py','recorded_obstacles.py','as2.py']})
    if inputs:
        doc=json.loads(Path(inputs).read_text(encoding='utf8'))
        if not isinstance(doc,dict):raise ValueError('Release inputs must map flat filenames to source paths')
        for name,path in doc.items():
            if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*',name):raise ValueError('Invalid release filename')
            files[name]=Path(path).resolve()
    missing=[str(path) for path in files.values() if not path.is_file()]
    if missing:raise ValueError('Missing release artifacts:\n'+'\n'.join(missing))
    return files


def prepare(output,inputs=None):
    files=sources(inputs)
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
    if not set(DEFAULT_FILES+['lio_registration.py','recorded_obstacles.py','as2.py'])<=names:
        raise ValueError('Incomplete navigation release')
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
    args=parser.parse_args()
    if args.rollback:return rollback()
    release=verify(args.release) if args.release else prepare(args.output,args.inputs)
    print(release)
    if args.deploy:deploy(release)


if __name__=='__main__':main()
