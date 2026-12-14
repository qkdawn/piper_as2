"""Provision mutual TLS and the Python 3.8 Zenoh runtime over the pinned installation link."""
from datetime import datetime, timedelta, timezone
import hashlib
from ipaddress import IPv4Address
import os
from pathlib import Path
import runpy
import subprocess
import urllib.request

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT/".cache"/"task-link"
WHEEL = ("https://files.pythonhosted.org/packages/a5/1d/9309130f890c6eb783703b5aa2c4718846900f810d123a1228c45416d871/"
         "eclipse_zenoh-1.5.1-cp38-abi3-manylinux_2_28_aarch64.whl")
SHA = "0f142a36241e50eb3b86f9c3b0149138d2d1d7b6dd2038589fe4c62e12e776ea"


def pair(folder, hosts):
    # The AS2 can boot with an unsynchronised RTC. Use a dedicated private CA per pair.
    def issue(label, authority=None):
        key = ec.generate_private_key(ec.SECP256R1())
        subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, label)])
        issuer, signer = authority or (subject, key)
        builder = (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer)
                   .serial_number(x509.random_serial_number()).public_key(key.public_key())
                   .not_valid_before(datetime(2025, 1, 1, tzinfo=timezone.utc))
                   .not_valid_after(datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=730))
                   .add_extension(x509.BasicConstraints(ca=not authority, path_length=None), critical=True))
        if label == "server":
            builder = builder.add_extension(x509.SubjectAlternativeName(
                [x509.IPAddress(IPv4Address(host)) for host in hosts]), critical=False)
        return builder.sign(signer, hashes.SHA256()), key

    ca, root_key = issue("AS2 capture")
    for role in ("server", "client"):
        target = folder/role
        target.mkdir(mode=0o700, parents=True)
        cert, key = issue(role, (ca.subject, root_key))
        (target/"ca.pem").write_bytes(ca.public_bytes(serialization.Encoding.PEM))
        (target/"cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        (target/"key.pem").write_bytes(key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        (target/"key.pem").chmod(0o600)


def install():
    deploy = runpy.run_path(str(ROOT/"script/deploy-as2.py"))
    remote, bind = deploy["remote"], deploy["wired_bind"]()
    remote("""test "$(uname -m)" = aarch64
test "$(id -un)" = unitree
test -f ~/as2_platform/current/task.py
systemctl --user show-environment >/dev/null""")
    CACHE.mkdir(parents=True, exist_ok=True)
    wheel = CACHE/"runtime.whl"
    if not wheel.exists():
        with urllib.request.urlopen(WHEEL, timeout=60) as response:
            data = response.read(32*1024**2)
        if hashlib.sha256(data).hexdigest() != SHA:
            raise ValueError("Unexpected Zenoh archive")
        wheel.write_bytes(data)
    if hashlib.sha256(wheel.read_bytes()).hexdigest() != SHA:
        raise ValueError("Unexpected Zenoh archive")
    if not (CACHE/"client").exists():
        pair(CACHE, ["192.168.123.18", "192.168.3.4"])
    release = "link-" + os.urandom(6).hex()
    remote(f"mkdir -m 700 ~/as2_platform/{release}")
    paths = [ROOT/"web/sensors/task_link.py", wheel, *(CACHE/"server"/n for n in ("ca.pem","cert.pem","key.pem"))]
    subprocess.run(["scp.exe","-q",*bind,"-o","BatchMode=yes","-o","StrictHostKeyChecking=yes",
                    *paths,"as2-edu:as2_platform/"+release+"/"],check=True)
    checks = "".join(hashlib.sha256(p.read_bytes()).hexdigest()+"  "+p.name+"\n" for p in paths)
    remote(f"""cd ~/as2_platform/{release}
sha256sum -c - <<'END'
{checks}END
chmod 600 key.pem
python3 -m zipfile -e runtime.whl .
export PYTHONPATH=$HOME/as2_platform/current
python3 -B -c 'import task, task_link; print(task.status()["phase"])'
mkdir -p ~/.config/systemd/user
unit=as2-task-link.service
file="$HOME/.config/systemd/user/$unit"
if test -e "$file"; then grep -qx '# AS2 managed task link' "$file"; fi
cat > "$file.tmp" <<'END'
# AS2 managed task link
[Unit]
Description=AS2 paired Zenoh capture service
[Service]
Environment=PYTHONPATH=%h/as2_platform/current
ExecStart=/usr/bin/python3 -B %h/as2_platform/{release}/task_link.py
Restart=on-failure
RestartSec=5
UMask=0077
[Install]
WantedBy=default.target
END
mv -T "$file.tmp" "$file"
systemctl --user daemon-reload
systemctl --user restart "$unit"
sleep 2
systemctl --user is-active --quiet "$unit"
systemctl --user enable "$unit"
echo {release}""")


if __name__ == "__main__":
    install()
