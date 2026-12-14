"""Unprivileged AS2 telemetry releases over the existing, pinned SSH alias."""
import argparse
import hashlib
from functools import lru_cache
from ipaddress import IPv4Address
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
SSH = ['ssh.exe','-T','-o','StrictHostKeyChecking=yes','-o','BatchMode=yes',
       '-o','ForwardAgent=no','-o','ConnectTimeout=6','as2-edu']
FILES = ['env.sh','task.py','arm.py','profile_as2.py','receive.py','paced.py','replay.py','sensors.yaml','build-lio.sh']
SOURCES = [
    ('HesaiTechnology-Spatial-Perception/FAST_LIO_Hesai','2783882405484c0c852eaffc3b07b26d1fff2556'),
    ('hku-mars/ikd-Tree','e2e3f4e9d3b95a9e66b1ba83dc98d4a05ed8a3c4'),
]


@lru_cache(maxsize=1)
def wired_bind():
    address = subprocess.check_output([
        shutil.which('pwsh.exe') or 'powershell.exe', '-NoProfile', '-File', str(ROOT/'script/as2-ssh.ps1'), '-ResolveOnly'
    ], text=True).strip()
    if not address:
        raise SystemExit('No AS2 Ethernet address. Check the cable and IPv4 settings.')
    return ['-o', 'BindAddress=' + str(IPv4Address(address))]


def remote(script):
    subprocess.run(SSH[:-1]+wired_bind()+[SSH[-1], 'bash -se'],input=('umask 077\n'+script+'\n').encode(),check=True)


def arm(body=False):
    """An SSH interruption after ARMED triggers one 120 s capture, never motion."""
    command = """cd ~/as2_platform || exit 1
if [ MODE = body ]; then grep -q body current/arm.py || exit 2; fi
umask 077
link=$(mktemp logs/link-XXXXXX) || exit 1
echo "$link.out"
nohup setsid python3 -B current/arm.py "$link" MODE </dev/null >"$link.out" 2>&1 &
while read beat; do
    echo "$beat" >>"$link"
    if grep -q ARMED "$link.out"; then echo ARMED; fi
done""".replace("MODE", "body" if body else "paced")
    with subprocess.Popen(SSH[:-1]+wired_bind()+['-o','ServerAliveInterval=2','-o','ServerAliveCountMax=2',
                          SSH[-1],command], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True) as child:
        log = child.stdout.readline().strip()
        if not re.fullmatch(r'logs/link-[A-Za-z0-9]{6}\.out', log):
            raise RuntimeError("could not create recording session")
        print(log, flush=True)
        try:
            for i in range(230):
                if child.poll() is not None:
                    break
                child.stdin.write('beat\n')
                child.stdin.flush()
                if i == 6:
                    if child.stdout.readline().strip() != 'ARMED':
                        raise RuntimeError("arming not confirmed")
                    print("ARMED: disconnecting SSH now triggers sensor recording", flush=True)
                time.sleep(1)
            else:
                child.stdin.write('cancel\n')
                child.stdin.flush()
        except BrokenPipeError:
            pass


def bridge_package(folder, arch="aarch64"):
    folder.mkdir(exist_ok=True, parents=True)
    files = ("onboard/bridge.py", "onboard/profile_as2.py", "onboard/bridge-ros.sh",
             "deploy/zenoh/as2-bridge.service", "deploy/zenoh/dds.json5", "deploy/zenoh/loopback.xml")
    for source in files:
        (folder/Path(source).name).write_bytes((ROOT/source).read_bytes().replace(b"\r\n", b"\n"))
    archive = ROOT/'.cache/zenoh/as2-linux'/f'zenoh-plugin-dds-1.10.2-{arch}-unknown-linux-gnu-standalone.zip'
    install = runpy.run_path(str(ROOT/'script/setup-zenoh.py'))['install']
    install('dds', archive if archive.exists() else None, linux_arch=arch, output=folder)
    return [folder/Path(source).name for source in files] + [folder/'zenoh-bridge-dds']


def install_bridge():
    release = 'releases/'+uuid.uuid4().hex[:12]
    remote(f"""test "$(uname -m)" = aarch64
test "$(id -un)" = unitree
test -f /opt/ros/foxy/setup.bash
ip -o -4 addr show | grep -F '192.168.123.18/' >/dev/null
systemctl --user show-environment >/dev/null
mkdir -p ~/as2_platform/bridge/releases
mkdir ~/as2_platform/bridge/{release}""")
    with tempfile.TemporaryDirectory() as tmp:
        paths = bridge_package(Path(tmp))
        checks = ''.join(hashlib.sha256(p.read_bytes()).hexdigest()+'  '+p.name+'\n' for p in paths)
        subprocess.run(['scp.exe','-q',*wired_bind(),'-o','BatchMode=yes','-o','StrictHostKeyChecking=yes',
                        *paths,'as2-edu:as2_platform/bridge/'+release+'/'],check=True)
    remote(f"""cd ~/as2_platform/bridge/{release}
sha256sum -c - <<'EOF'
{checks}EOF
chmod 700 zenoh-bridge-dds
./zenoh-bridge-dds --version
bash bridge-ros.sh check
cd ../..
bash -s {release} <<'INSTALL'
{(ROOT/'onboard/activate-bridge.sh').read_text(encoding="utf8")}
INSTALL""")


def deploy():
    release = 'releases/'+uuid.uuid4().hex[:12]
    remote(f"""
test "$(uname -m)" = aarch64
test -f /opt/ros/foxy/setup.bash
mkdir -p ~/as2_platform
cd ~/as2_platform
mkdir -p ros2_ws/src releases logs maps recordings config models docker
mkdir {release}
""")
    paths = [ROOT/'onboard'/f for f in FILES]
    checks = ''.join(hashlib.sha256(p.read_bytes()).hexdigest()+'  '+p.name+'\n' for p in paths)
    subprocess.run(['scp.exe','-q',*wired_bind(),'-o','BatchMode=yes','-o','StrictHostKeyChecking=yes',
                    *paths,'as2-edu:as2_platform/'+release+'/'],check=True)
    remote(f"""
cd ~/as2_platform
exec 8>logs/acquire.lock
flock -n 8
cd {release}
sha256sum -c - <<'EOF'
{checks}EOF
sed -i 's/\\r$//' *.sh
for f in *.sh; do bash -n "$f"; done
python3 -B -c 'import ast,glob; [ast.parse(open(p).read()) for p in glob.glob("*.py")]'
cd ../..
test ! -e current || test -L current
ln -s {release} {release}/link
if test -L current; then
    ln -s "$(readlink current)" {release}/old
    mv -Tf {release}/old previous
fi
mv -Tf {release}/link current
readlink current
""")


def stage_lio():
    """Send the two pinned Git trees only. No Jetson internet or sudo needed."""
    cache = ROOT/'.cache/fast-lio-as2'
    with tempfile.TemporaryDirectory() as tmp:
        paths = []
        for i, ((repo,rev),source) in enumerate(zip(SOURCES,[cache,cache/'include/ikd-Tree'])):
            if not (source/'.git').exists():
                source = Path(tmp)/str(i)
                subprocess.run(['git','init','-q',source],check=True)
                subprocess.run(['git','-C',source,'fetch','--depth=1',
                                'https://github.com/'+repo+'.git',rev],check=True)
            out = Path(tmp)/('source%d.tar.gz'%i)
            args = ['git','-C',source,'archive','--format=tar.gz','-o',out,rev]
            if i==0:
                args += ['CMakeLists.txt','package.xml','LICENSE','THIRD_PARTY_NOTICES.md',
                         'include','src','msg','tools','config','launch','rviz']
            subprocess.run(args,check=True)
            paths.append(out)
        stage = 'releases/src-'+uuid.uuid4().hex[:12]
        remote(f'cd ~/as2_platform && test ! -e ros2_ws/src/fast_lio && mkdir {stage} || exit 1')
        subprocess.run(['scp.exe','-q',*wired_bind(),'-o','BatchMode=yes','-o','StrictHostKeyChecking=yes',
                        *paths,'as2-edu:as2_platform/'+stage+'/'],check=True)
        checks = ''.join(hashlib.sha256(p.read_bytes()).hexdigest()+'  '+p.name+'\n' for p in paths)
        remote(f"""
cd ~/as2_platform/{stage}
sha256sum -c - <<'EOF'
{checks}EOF
mkdir lio
tar -mxzf source0.tar.gz -C lio
mkdir -p lio/include/ikd-Tree
tar -mxzf source1.tar.gz -C lio/include/ikd-Tree
test ! -e ../../ros2_ws/src/fast_lio
mv -T lio ../../ros2_ws/src/fast_lio
""")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['install-bridge','rollback-bridge','inspect-bridge','inspect-sensors','install','status','rollback','record','idle','arm','arm-body','body','paced','pair','imu','cloud','lio-idle','stage-lio','build-lio','logs','replay'])
    parser.add_argument('--bag')
    parser.add_argument('--seconds',type=int,default=30)
    a = parser.parse_args()
    if not 5 <= a.seconds <= (180 if a.action == 'replay' else 120):
        parser.error('duration must be 5..120 seconds (replay up to 180)')
    cd = 'cd ~/as2_platform\n'
    if a.action == 'install-bridge':
        install_bridge()
    elif a.action == 'rollback-bridge':
        remote("cd ~/as2_platform/bridge\nset -- \"$(readlink previous)\"\n" +
               (ROOT/'onboard/activate-bridge.sh').read_text(encoding="utf8"))
    elif a.action == 'inspect-bridge':
        remote("""id -un
hostname
uname -sm
python3 --version
ip -br -4 addr show up
ip -4 route show default
df -h "$HOME"
free -m
for f in /opt/ros/foxy/setup.bash ~/cyclonedds_ws/install/local_setup.bash \
         ~/unitree_ros2/cyclonedds_ws/install/local_setup.bash ~/as2_platform/current/env.sh \
         ~/as2_platform/bridge/current/zenoh-bridge-dds; do
    if test -r "$f"; then echo "found $f"; else echo "missing $f"; fi
done
systemctl --user is-active as2-bridge.service || true
""")
    elif a.action == 'inspect-sensors':
        remote((ROOT/'onboard'/'inspect-sensors.sh').read_text())
    elif a.action == 'install':
        deploy()
    elif a.action in ('arm', 'arm-body'):
        arm(a.action == 'arm-body')
    elif a.action == 'status':
        remote(cd+'readlink current; free -m; df -h .; timedatectl show -p NTPSynchronized; du -sh recordings; ls -t logs/*.json | head')
    elif a.action == 'logs':
        remote(cd+'ls -t logs/*.json | head -6 | xargs -r -n1 python3 -c \'import json,sys; print(json.load(open(sys.argv[1]))["report"])\'')
    elif a.action == 'rollback':
        remote(cd+"""exec 8>logs/acquire.lock
flock -n 8
test -L previous && test -d previous || exit 1
ln -s "$(readlink previous)" previous/restore-link
mv -Tf previous/restore-link current
readlink current""")
    elif a.action == 'stage-lio':
        stage_lio()
    elif a.action == 'build-lio':
        remote(cd+'bash current/build-lio.sh')
    elif a.action == 'replay':
        if not re.fullmatch('(?:record|paced|body)-[0-9a-f]{12}|probe02',a.bag or ''):
            parser.error('supply a recording directory name using --bag')
        remote(cd+f'bash current/env.sh replay {a.seconds} --bag {a.bag}')
    else:
        remote(cd+f'bash current/env.sh {a.action} {a.seconds}')


if __name__ == '__main__':
    main()
