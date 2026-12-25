"""Approve a verified colleague from a paired Windows workstation."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "workstation")]

from runtime.config.as2_target import configured
from runtime.config.ssh_enrollment import approve, fingerprint, parse_request, suite
from scripts.deployment.ssh import SSH, tunnel_options

# Only the canonical public key travels on stdin. Preserve existing key restrictions.
AUTHORIZE = r"""
import fcntl, os, pathlib, pwd, sys
if pwd.getpwuid(os.getuid()).pw_name != "unitree":
    sys.exit("Unexpected SSH account")
host = pathlib.Path("/etc/ssh/ssh_host_ed25519_key.pub").read_text().strip()
key = sys.stdin.buffer.read().strip()
folder = pathlib.Path.home() / ".ssh"
folder.mkdir(mode=0o700, exist_ok=True)
os.umask(0o077)
with (folder / "authorized_keys").open("a+b") as file:
    fcntl.flock(file, fcntl.LOCK_EX)
    file.seek(0)
    old = file.read()
    for line in old.splitlines():
        if key.split()[1] in line.split():
            if line.split()[:2] != key.split():
                sys.exit("Existing key has restrictions or is commented out. Review authorized_keys.")
            break
    else:
        file.write((b"\n" if old and not old.endswith(b"\n") else b"") + key + b"\n")
        file.flush()
print(host)
"""


def main():
    suite()  # Check local HPKE support before granting shell access.
    target = configured()
    code = "".join(input("粘贴申请码：").split())
    recipient, login = parse_request(code)
    secret = (target.folder / "ssh.key").read_bytes()
    if len(secret) != 32:
        raise ValueError("请核对管理员电脑上的 SSH 配对记录")
    print(f"默认 Orin · {target.ip} · unitree\n个人公钥 {login}\n申请指纹 {fingerprint(code)}")
    if input("请与申请人核对指纹。授予该公钥 unitree 登录权限请输入 YES：") != "YES":
        return
    command = ["-S", "none", "-o", "ClearAllForwardings=yes", "-o", "HostKeyAlgorithms=ssh-ed25519"]
    remote = "systemctl --user is-active --quiet as2-ssh.service && python3 -c '" + AUTHORIZE + "'"
    result = subprocess.run([SSH[0], *tunnel_options(target), *command, *SSH[1:], remote],
                            input=login.encode("ascii"), stdout=subprocess.PIPE, check=True)
    host = result.stdout.decode("utf-8").strip().splitlines()[-1]
    print("请通过已确认身份的私聊将授权码发回申请人：")
    print(approve(recipient, login, host, secret))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError, IndexError, EOFError) as exc:
        raise SystemExit(f"未生成授权码。若已确认授权，请核对机载公钥记录。{exc}") from None
