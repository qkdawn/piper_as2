"""AS2 telemetry releases over pinned SSH or paired local WebRTC."""
import argparse
import hashlib
import json
from functools import lru_cache
from ipaddress import IPv4Address
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile
import sys
import time
import uuid

from orin_sudo import password_input

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))
from onboard.deployment.common import release_actions as actions
from onboard.deployment.common.release_actions import CHECK_SCRIPTS

SSH = ['ssh.exe','-T','-o','StrictHostKeyChecking=yes','-o','BatchMode=yes',
       '-o','ForwardAgent=no','-o','ConnectTimeout=6','as2-edu']
FILES = ['deployment/common/env.sh','data/arm.py','data/paced.py','data/profile_as2.py',
         'communication/receive.py','mapping/fastlio/fastlio.yaml','mapping/fastlio/replay.py',
         'mapping/preview/preview.py','mapping/preview/preview.cpp','data/sensors.yaml','mapping/fastlio/build-lio.sh']
SOURCES = [
    ('HesaiTechnology-Spatial-Perception/FAST_LIO_Hesai','2783882405484c0c852eaffc3b07b26d1fff2556'),
    ('hku-mars/ikd-Tree','e2e3f4e9d3b95a9e66b1ba83dc98d4a05ed8a3c4'),
]


@lru_cache(maxsize=1)
def wired_bind():
    address = subprocess.check_output([
        shutil.which('pwsh.exe') or 'powershell.exe', '-NoProfile', '-File', str(ROOT/'script/communication/as2-ssh.ps1'), '-ResolveOnly'
    ], text=True).strip()
    if not address:
        raise SystemExit('No AS2 Ethernet address. Check the cable and IPv4 settings.')
    return ['-o', 'BindAddress=' + str(IPv4Address(address))]


def tunnel_options():
    python = ROOT / ".venv-webrtc/Scripts/python.exe"
    proxy = ROOT / "script/communication/ssh_proxy.py"
    return ['-o', 'ConnectTimeout=40', '-o', f'ProxyCommand="{python}" "{proxy}"',
            '-o', 'HostKeyAlias=192.168.123.18']


def remote(script, opts=None):
    subprocess.run([SSH[0], *(opts or wired_bind()), *SSH[1:-1]]+[SSH[-1], 'bash -se'],input=('umask 077\n'+script+'\n').encode(),check=True)


def prepare_slam(via_dhcp):
    """One-time network preparation on the pinned Orin."""
    if via_dhcp:
        source = subprocess.check_output([
            shutil.which('pwsh.exe') or 'powershell.exe', '-NoProfile', '-Command',
            "Get-NetAdapter -Physical | Where-Object { $_.Status -eq 'Up' -and $_.InterfaceType -eq 6 } | "
            "ForEach-Object { Get-NetIPAddress -InterfaceIndex $_.ifIndex -AddressFamily IPv4 "
            "-AddressState Preferred -ErrorAction SilentlyContinue } | "
            "Where-Object { $_.PrefixLength -eq 24 -and $_.IPAddress -eq '192.168.3.99' } | "
            "Select-Object -ExpandProperty IPAddress"
        ], text=True).strip()
        if source != '192.168.3.99':
            raise SystemExit('Need 192.168.3.99/24 on a direct Ethernet interface.')
        opts = ['-o', 'HostName=192.168.3.4', '-o', 'BindAddress='+source]
    else:
        opts = wired_bind() + ['-o', 'HostName=192.168.123.18']
    script = (ROOT/'onboard/deployment/mapping/prepare-slam.sh').read_text(encoding='utf8')
    terminal(script, opts, sudo=True)


def terminal(script, opts=None, *, sudo=False):
    bind = opts or wired_bind()
    password = password_input() if sudo else None
    if password:
        # Never echo a password through a PTY. Only sudo may read this pipe.
        script = "sudo -S -p '' -v || exit 1\nexec </dev/null\n" + script + "\nexit $?"
    subprocess.run([SSH[0], '-T' if password else '-tt', *bind, *SSH[2:-1],
                    '-o', 'HostKeyAlias=192.168.123.18', SSH[-1],
                    'bash -c '+shlex.quote(script)], input=password, check=True)


def arm(mode='record'):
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
done""".replace("MODE", mode)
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


def validate_config(paths):
    config = ROOT / 'onboard/mapping/fastlio/fastlio.yaml'
    if config in paths:
        frozen = json.loads((ROOT / 'onboard/navigation/config/configuration.json').read_bytes())
        if hashlib.sha256(config.read_bytes()).hexdigest() != frozen['fastlio_sha256']:
            raise ValueError('FAST-LIO parameters differ from the frozen navigation release')


def upload(paths, release, opts=None):
    validate_config(paths)
    checks = ''.join(hashlib.sha256(p.read_bytes()).hexdigest()+'  '+p.name+'\n' for p in paths)
    subprocess.run(['scp.exe','-q',*(opts or wired_bind()),'-o','BatchMode=yes','-o','StrictHostKeyChecking=yes',
                    *paths,'as2-edu:as2_platform/'+release+'/'],check=True)
    return f"sha256sum -c - <<'EOF'\n{checks}EOF"


def install_storage():
    release = "storage-" + uuid.uuid4().hex[:12]
    files = [ROOT/"onboard/data/storage_service.py", ROOT/"onboard/data/as2-storage.service",
             ROOT/"script/data/as2_storage_remote.py", ROOT/"script/data/storage_wire.py",
             ROOT/"onboard/deployment/common/env.sh"]
    install_paired("storage", release, files)


def install_deployer():
    release = "deploy-" + uuid.uuid4().hex[:12]
    files = [ROOT/"onboard/deployment/common"/name for name in
             ("deploy_service.py", "as2-deploy.service", "env.sh", "release_actions.py")]
    install_paired("deploy", release, files + [ROOT/"script/data/storage_wire.py"])


def install_paired(service, release, files):
    remote(f"""cd ~/as2_platform
test -d recordings && test -d logs || exit 1
mkdir -p config
mkdir {release}
if ! test -e config/{service}.key; then
    python3 -c 'import secrets; open("config/{service}.key","xb").write(secrets.token_bytes(32))'
fi
chmod 600 config/{service}.key""")
    checks = upload(files, release)
    remote(f"""cd ~/as2_platform/{release}
{checks}
bash env.sh {service}-check
systemctl --user show-environment >/dev/null""")
    # Use the pinned host only. Never print the pairing key or send it to the browser.
    key = subprocess.check_output(SSH[:-1]+wired_bind()+[SSH[-1], f'cat ~/as2_platform/config/{service}.key'])
    if len(key) != 32:
        raise ValueError(f"Invalid {service} pairing key")
    target = Path.home()/f".config/as2/{service}.key"
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if target.exists() and target.read_bytes() != key:
        raise ValueError("This computer is already paired with another device")
    if not target.exists():
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as tmp:
            tmp.write(key)
        Path(tmp.name).replace(target)
    remote(f"""cd ~/as2_platform
ln -s {release} {release}.next
mv -Tf {release}.next {service}-current
install -Dm644 {service}-current/as2-{service}.service "$HOME/.config/systemd/user/as2-{service}.service"
systemctl --user daemon-reload
systemctl --user enable as2-{service}.service
systemctl --user restart as2-{service}.service
sleep 3
systemctl --user is-active as2-{service}.service""")


def install_cbf_preview(wireless=False):
    release = "cbf-preview-" + uuid.uuid4().hex[:12]
    files = [ROOT/"onboard/control/cbf_preview.py", ROOT/"onboard/control/as2-cbf-preview.service",
             ROOT/"ros2_ws/src/as2_localization/as2_localization/cbf.py"]
    if wireless:
        return wireless_deploy("cbf", files)
    remote("cd ~/as2_platform && mkdir " + release)
    checks = upload(files, release)
    remote(f"cd ~/as2_platform/{release}\n{checks}\n" + actions.cbf(release))


def install_slam(opts=None):
    release = 'slam-' + uuid.uuid4().hex[:12]
    names = ('deployment/common/env.sh', 'data/profile_as2.py', 'data/sensors.yaml', 'mapping/fastlio/fastlio.yaml', 'mapping/fastlio/replay.py',
             'mapping/preview/preview.py', 'mapping/preview/preview.cpp', 'mapping/fastlio/slam.py',
             'deployment/mapping/as2-onboard.service', 'deployment/mapping/activate-slam.sh', 'deployment/mapping/verify-slam.sh')
    files = [ROOT/'onboard'/name for name in names]
    shared = ROOT/'ros2_ws/src/as2_localization/as2_localization'
    files.extend(shared/name for name in ('rtab_survey.py','memory.py','lio_map.py'))
    files.extend([ROOT/'onboard/mapping/fastlio/registered_survey.py',
                  ROOT/'onboard/mapping/localization/nav_sensors.py',
                  ROOT/'onboard/mapping/localization/nav_calibration.py',
                  ROOT/'ros2_ws/src/as2_localization/src/memory_worker.cpp',
                  ROOT/'onboard/deployment/mapping/CMakeLists.txt',
                  ROOT/'script/mapping/static_cloud.py'])
    remote(f"""cd ~/as2_platform
test -x static-map/bin/python && test -r config/navigation-frames.json || exit 1
command -v cmake >/dev/null
test -x ros2_ws/install/fast_lio/lib/fast_lio/fastlio_mapping
test -d maps && test -d logs && test -d recordings
systemctl --user show-environment >/dev/null
command -v systemctl >/dev/null
mkdir {release}""", opts)
    checks = upload(files, release, opts)
    remote(f"""cd ~/as2_platform/{release}
{checks}
{CHECK_SCRIPTS}
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --parallel 2
cp build/worker ./worker
bash env.sh slam-check
sed -i 's/\\r$//' as2-onboard.service
""", opts)
    # Without a PTY, sudo's timestamp is tied to the invoking shell's PID.
    # Replace that shell in place and keep the logger in a separate process.
    terminal(f"""set -eo pipefail
cd ~/as2_platform/{release}
if [[ -t 0 ]]; then sudo -v; fi
exec bash activate-slam.sh > >(tee ../logs/{release}.install) 2>&1""", opts, sudo=True)


def deploy():
    release = 'releases/'+uuid.uuid4().hex[:12]
    remote(f"""
test "$(uname -m)" = aarch64
test -f /opt/ros/foxy/setup.bash
mkdir -p ~/as2_platform
cd ~/as2_platform
mkdir -p ros2_ws/src releases logs maps recordings config models
mkdir {release}
""")
    paths = [ROOT/'onboard'/f for f in FILES]
    checks = upload(paths, release)
    remote(actions.install(release, checks))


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
        checks = upload(paths, stage)
        remote(f"""cd ~/as2_platform/{stage}
{checks}
mkdir lio
tar -mxzf source0.tar.gz -C lio
mkdir -p lio/include/ikd-Tree
tar -mxzf source1.tar.gz -C lio/include/ikd-Tree
test ! -e ../../ros2_ws/src/fast_lio
mv -T lio ../../ros2_ws/src/fast_lio
""")


def wireless_deploy(action, paths=()):
    from script.deployment.wireless import run
    run(action, paths)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['install-ssh','install-deployer','prepare-slam','install-storage','install-cbf-preview','install-slam','verify-slam','inspect-sensors','install','status','rollback','record','idle','arm','arm-body','arm-paced','arm-paced-body','paced','paced-body','body','pair','imu','cloud','lio-idle','stage-lio','build-lio','logs','replay'])
    parser.add_argument('--via-dhcp', action='store_true', help='Prepare via the previous Orin DHCP address')
    parser.add_argument('--wireless', action='store_true', help='Use paired local WebRTC instead of SSH')
    parser.add_argument('--bag')
    parser.add_argument('--seconds',type=int,default=30)
    a = parser.parse_args()
    if not 5 <= a.seconds <= (180 if a.action == 'replay' else 120):
        parser.error('duration must be 5..120 seconds (replay up to 180)')
    cd = 'cd ~/as2_platform\n'
    if a.via_dhcp and a.action != 'prepare-slam':
        parser.error('--via-dhcp only applies to prepare-slam')
    if a.wireless:
        if a.action == 'install-slam':
            return install_slam(tunnel_options())
        if a.action == 'verify-slam':
            return terminal((ROOT/'onboard/deployment/mapping/verify-slam.sh').read_text(encoding='utf8'),
                            tunnel_options())
        if a.action == 'install':
            paths = [ROOT/'onboard'/f for f in FILES]
            validate_config(paths)
            return wireless_deploy("install", paths)
        if a.action == 'install-cbf-preview':
            return install_cbf_preview(True)
        if a.action in ('status', 'rollback'):
            return wireless_deploy(a.action)
        parser.error('Wireless supports install-slam, verify-slam, install, install-cbf-preview, status and rollback')
    if a.action == 'install-ssh':
        files = [ROOT/"onboard/deployment/common"/name for name in
                 ("ssh_service.py", "as2-ssh.service", "env.sh")]
        install_paired("ssh", "ssh-" + uuid.uuid4().hex[:12], files + [ROOT/"script/data/storage_wire.py"])
    elif a.action == 'install-deployer':
        install_deployer()
    elif a.action == 'prepare-slam':
        prepare_slam(a.via_dhcp)
    elif a.action == 'install-storage':
        install_storage()
    elif a.action == 'install-cbf-preview':
        install_cbf_preview()
    elif a.action == 'install-slam':
        install_slam()
    elif a.action == 'verify-slam':
        terminal((ROOT/'onboard/deployment/mapping/verify-slam.sh').read_text(encoding='utf8'))
    elif a.action == 'inspect-sensors':
        remote((ROOT/'onboard/deployment/common/inspect-sensors.sh').read_text())
    elif a.action == 'install':
        deploy()
    elif a.action in ('arm', 'arm-body', 'arm-paced', 'arm-paced-body'):
        arm(a.action[4:] if a.action != 'arm' else 'record')
    elif a.action == 'status':
        remote(cd+'readlink current; free -m; df -h .; timedatectl show -p NTPSynchronized; du -sh recordings; ls -t logs/*.json | head')
    elif a.action == 'logs':
        remote(cd+'ls -t logs/*.json | head -6 | xargs -r -n1 python3 -c \'import json,sys; print(json.load(open(sys.argv[1]))["report"])\'')
    elif a.action == 'rollback':
        remote(cd+actions.ROLLBACK)
    elif a.action == 'stage-lio':
        stage_lio()
    elif a.action == 'build-lio':
        remote(cd+'bash current/build-lio.sh')
    elif a.action == 'replay':
        if not re.fullmatch('(?:record|paced|paced-body|body)-[0-9a-f]{12}',a.bag or ''):
            parser.error('supply a recording directory name using --bag')
        remote(cd+f'bash current/env.sh replay {a.seconds} --bag {a.bag}')
    else:
        remote(cd+f'bash current/env.sh {a.action} {a.seconds}')


if __name__ == '__main__':
    main()
