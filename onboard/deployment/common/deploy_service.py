"""Paired uSLAM release installer. Only local, predefined actions are dispatched."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

if __package__:
    from script.data import storage_wire as wire
    from . import release_actions as actions
else:
    import storage_wire as wire
    import release_actions as actions

LINKS = {"nav": "navigation-current", "install": "current", "cbf": "cbf-preview-current"}
ROLLBACK = {"nav-rollback": actions.NAV_ROLLBACK, "rollback": actions.ROLLBACK}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class DeployService(wire.Service):
    def __init__(self, root, cipher):
        self.stage = None
        self.process = None
        self.job = {}
        super().__init__(root, cipher, wire.DEPLOY_COMMAND, wire.DEPLOY_REPLY)

    def reset(self):
        if self.stage:
            self.stage.cleanup()
            self.stage = None

    def begin(self, query):
        action, files = query["action"], query["files"]
        if action not in LINKS or not files:
            raise ValueError("Unknown package")
        for name, checksum in files.items():
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name) or not re.fullmatch("[0-9a-f]{64}", checksum):
                raise ValueError("Bad manifest")
        self.reset()
        self.stage = tempfile.TemporaryDirectory(dir=self.root, prefix=".upload-")
        self.action, self.files = action, files
        current = self.root / LINKS[action]
        missing = []
        for name, checksum in files.items():
            source = current / name
            if source.is_file() and not source.is_symlink() and digest(source) == checksum:
                shutil.copyfile(source, Path(self.stage.name) / name)
            else:
                missing.append(name)
        return missing

    def chunk(self, query):
        name, pos = query["name"], query["pos"]
        if not self.stage or name not in self.files:
            raise ValueError("Not in manifest")
        path = Path(self.stage.name) / name
        block = base64.b64decode(query["block"], validate=True)
        with path.open("a+b") as output:
            # Lost ACKs can repeat a block. Never append it twice.
            if output.tell() == pos:
                output.write(block)
            elif output.tell() != pos + len(block):
                raise ValueError("Bad position")
        return pos + len(block)

    def prepare(self, action, token):
        if action in ROLLBACK:
            return self.root, ROLLBACK[action]
        if not self.stage or action != self.action:
            raise ValueError("No upload")
        folder = Path(self.stage.name)
        for name, checksum in self.files.items():
            if digest(folder / name) != checksum:
                raise ValueError("Checksum mismatch")
        if action == "nav":
            manifest = "".join(f"{sha}  {name}\n" for name, sha in sorted(self.files.items())
                               if name != "SHA256SUMS").encode()
            if (folder / "SHA256SUMS").read_bytes() != manifest:
                raise ValueError("Invalid navigation manifest")
            release = "nav-" + self.files["SHA256SUMS"][:16]
            script = actions.NAV
        elif action == "install":
            release = "releases/" + token[:12]
            (self.root / "releases").mkdir(exist_ok=True)
            script = actions.install(release, "")
        else:
            release = "cbf-preview-" + token[:12]
            script = actions.cbf(release)
        destination = self.root / release
        if destination.exists():
            if action != "nav" or destination.is_symlink() or any(
                    (destination / name).is_symlink() or digest(destination / name) != sha
                    for name, sha in self.files.items()):
                raise ValueError("Conflicting release")
            if (self.root / LINKS[action]).resolve() == destination.resolve():
                # Rechecking the same release must not overwrite the rollback snapshot.
                script = "bash verify-navigation.sh\nsystemctl --user is-active as2-navigation.service"
        else:
            folder.rename(destination)
        self.reset()
        return destination, script

    def status(self):
        result = dict(self.job)
        if self.process:
            result["exit"] = self.process.poll()
            with self.log.open("rb") as log:
                log.seek(max(0, self.log.stat().st_size - 900))
                result["log"] = log.read().decode(errors="replace")
        result["links"] = {key: os.readlink(self.root / link) for key, link in LINKS.items()
                           if (self.root / link).is_symlink()}
        return result

    def dispatch(self, query):
        op = query["op"]
        if op == "status":
            return self.status()
        if op == "commit" and self.job and query["token"] == self.job["token"]:
            return self.status()
        if self.process and self.process.poll() is None:
            raise ValueError("Busy")
        if op == "begin":
            return self.begin(query)
        if op == "chunk":
            return self.chunk(query)
        if op != "commit" or not re.fullmatch("[0-9a-f]{32}", query["token"]):
            raise ValueError("Invalid action")
        action, token = query["action"], query["token"]
        folder, script = self.prepare(action, token)
        # Do not leak the Foxy transport environment into Lyrical or build processes.
        env = {k: os.environ[k] for k in ("HOME", "USER", "PATH", "XDG_RUNTIME_DIR",
                                         "DBUS_SESSION_BUS_ADDRESS", "LANG") if k in os.environ}
        log = self.root / "logs" / ("deploy-" + token + ".log")
        with log.open("xb") as output:
            self.process = subprocess.Popen(["bash", "-ec", script], cwd=folder, env=env,
                                            stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT)
        self.log = log
        self.job = dict(action=action, token=token)
        if action not in ROLLBACK:
            self.job["release"] = str(folder.relative_to(self.root))
        return self.status()

    def read(self, query):
        data = json.dumps(self.dispatch(query), ensure_ascii=False).encode()
        return len(data), data


if __name__ == "__main__":
    home = Path.home() / "as2_platform"
    wire.spin(DeployService(home, wire.load_key(home / "config/deploy.key")), "as2_deploy")
