"""Build the same verified release over either pinned SSH transport."""
import hashlib
import json
from pathlib import Path
import re
import uuid

from onboard.deployment.common import release_actions as actions

LINKS = {"nav": "navigation-current", "install": "current", "cbf": "cbf-preview-current"}
ROLLBACK = {"nav-rollback": actions.NAV_ROLLBACK, "rollback": actions.ROLLBACK}


def credentials():
    path = Path.home() / ".config/as2/deploy.key"
    if not path.is_file() or path.stat().st_size != 32:
        raise SystemExit("Pair this computer first: deploy-as2.py install-deployer (wired SSH)")
    # Sent only on pinned SSH stdin. The deployment key never goes in argv or logs.
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return (f"echo '{digest}  config/deploy.key' | sha256sum --status -c - "
            "|| { echo 'Deployment pairing mismatch' >&2; exit 1; }")


def manifest(paths):
    names = set()
    lines = []
    for path in paths:
        if path.name in names or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", path.name):
            raise ValueError("Invalid or duplicate release filename")
        names.add(path.name)
        lines.append(hashlib.sha256(path.read_bytes()).hexdigest() + "  " + path.name + "\n")
    return "".join(lines)


def stage_files(remote, scp, opts, action, paths, release, token, auth):
    checks = manifest(paths)
    stage = ".upload-" + token
    link = LINKS[action]
    bootstrap = "mkdir -p ~/as2_platform" if action == "install" and not auth else ""
    setup = ""
    if action == "install":
        setup = """test "$(uname -m)" = aarch64
test -f /opt/ros/foxy/setup.bash
mkdir -p ros2_ws/src releases logs maps recordings config models"""
    missing = remote(f"""{bootstrap}
cd ~/as2_platform
{auth}
{setup}
mkdir {stage}
while read -r digest name; do
    file="{link}/$name"
    if [[ -f $file && ! -L $file ]] && echo "$digest  $file" | sha256sum --status -c -; then
        cp --reflink=auto "$file" "{stage}/$name"
    else
        echo "$name"
    fi
done <<'FILES'
{checks}FILES""", opts, capture=True).splitlines()
    files = {p.name: p for p in paths}
    print(f"Uploading {len(missing)}/{len(files)} files", flush=True)
    if missing:
        scp([files[name] for name in missing], stage, opts)
    verify = f"""while read -r digest name; do
    test ! -L "$name"
    echo "$digest  $name" | sha256sum --quiet -c -
done <<'FILES'
{checks}FILES"""
    promote = f"""cd {stage}
{verify}
cd ..
mv -T {stage} {release}
cd {release}"""
    if action == "nav":
        # An existing immutable release may be retried, never overwritten.
        promote = f"""if [[ -d {release} && ! -L {release} ]]; then
    cd {release}
    {verify}
    cd ..
    rm -r -- {stage}
    cd {release}
    if [[ . -ef ../navigation-current ]]; then
        bash verify-navigation.sh
        systemctl --user is-active as2-navigation.service
        exit 0
    fi
else
    {promote}
fi"""
    steps = {"nav": actions.NAV, "install": actions.install(release), "cbf": actions.cbf(release)}
    return promote + "\n" + steps[action] + f'\ntest "$HOME/as2_platform/{link}" -ef "$HOME/as2_platform/{release}"'


STATUS = """python3 - <<'PY'
import json, os
from pathlib import Path
latest = Path("logs/.deploy-latest.json")
result = json.loads(latest.read_bytes()) if latest.exists() else {}
if result:
    base = Path("logs/deploy-" + result["token"])
    code = base.with_suffix(".exit")
    result["exit"] = int(code.read_text()) if code.exists() else None
    with base.with_suffix(".log").open("rb") as log:
        log.seek(max(0, os.fstat(log.fileno()).st_size - 900))
        result["log"] = log.read().decode(errors="replace")
result["links"] = {k: os.readlink(v) for k,v in LINKS.items() if os.path.islink(v)}
print(json.dumps(result))
PY""".replace("LINKS", repr(LINKS))


def detached(action, release, token, script):
    job = dict(action=action, token=token)
    if release:
        job["release"] = release
    # No --pipe: systemd owns the process and its file descriptors even if SSH
    # disappears. A fixed transient unit serializes commits, including rollback.
    return f"""mkdir -p logs
base="$PWD/logs/deploy-{token}"
set -C
cat > "$base.sh" <<'JOB'
set -e
umask 077
cd "$HOME/as2_platform"
base="$PWD/logs/deploy-{token}"
exec >"$base.log" 2>&1
rm -- "$base.sh"
trap 'code=$?; echo "$code" >"$base.tmp"; mv -T "$base.tmp" "$base.exit"' EXIT
echo '{json.dumps(job)}' >"$base.json"
mv -Tf "$base.json" logs/.deploy-latest.json
{script}
JOB
set +C
rc=0
systemd-run --user --quiet --wait --collect --unit=as2-release --property=NoNewPrivileges=yes /bin/bash "$base.sh" || rc=$?
{STATUS}
exit "$rc" """


def publish(action, paths, opts, remote, scp):
    auth = credentials() if opts else ""
    prefix = f"cd ~/as2_platform\n{auth}\n"
    if action == "status":
        return remote(prefix + STATUS, opts)
    token = uuid.uuid4().hex
    release = None
    if action in ROLLBACK:
        script = ROLLBACK[action]
    else:
        if action == "nav":
            raw = (paths[0].parent / "SHA256SUMS").read_bytes()
            release = "nav-" + hashlib.sha256(raw).hexdigest()[:16]
            if paths[0].parent.name != release:
                raise ValueError("Navigation release identity mismatch")
        else:
            release = {"install": "releases/", "cbf": "cbf-preview-"}[action] + token[:12]
        script = stage_files(remote, scp, opts, action, paths, release, token, auth)
    if opts:
        print(f"Installing {action} ({token}). If disconnected, check status --wireless.", flush=True)
        script = detached(action, release, token, script)
    remote(prefix + script, opts)
