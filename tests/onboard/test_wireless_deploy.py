"""Real uSLAM frames, temporary Orin home and no robot or systemd access."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from onboard.deployment.common import deploy_service as device
from script.deployment import wireless
from script.data import storage_wire as wire
from tests.fixtures.as2_fixture import webrtc_imports

with webrtc_imports():
    from data.library.storage_link import Wireless, USLAM_COMMAND, USLAM_REPORT


class Peer:
    is_connected = True

    def __init__(self, server):
        self.server = server
        self.drop = set()
        self.ops = []

    def subscribe(self, topic, callback):
        assert topic == USLAM_REPORT
        self.receive = callback
        return lambda: setattr(self, "receive", None)

    def publish(self, topic, text):
        assert topic == USLAM_COMMAND and len(text) <= 14000
        raw = wire.unseal(self.server.cipher, wire.DEPLOY_COMMAND, text)
        op = json.loads(raw[16:])["op"]
        self.ops.append(op)
        self.last = text
        replies = list(self.server.respond(json.dumps(text)))
        if op in self.drop:
            self.drop.remove(op)
            return
        for reply in replies:
            self.receive({"data": {"data": reply}})


class WirelessDeployment(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "as2_platform"
        (self.root / "logs").mkdir(parents=True)
        self.cipher = wire.AESGCM(os.urandom(32))
        self.server = device.DeployService(self.root, self.cipher)
        self.addCleanup(self.server.reset)
        self.peer = Peer(self.server)

    def test_incremental_retry_and_commit_once(self):
        current = self.root / "navigation-current"
        current.mkdir()
        binary = self.base / "cmu_live"
        binary.write_bytes(os.urandom(20000))
        (current / binary.name).write_bytes(binary.read_bytes())
        code = self.base / "navigation.py"
        code.write_bytes(os.urandom(16000))
        manifest = self.base / "SHA256SUMS"
        manifest.write_bytes("".join(f"{device.digest(p)}  {p.name}\n" for p in (binary, code)).encode())
        self.peer.drop.update(("chunk", "commit"))
        with patch.object(device.subprocess, "Popen") as launch:
            launch.return_value.poll.return_value = 0
            status = self.server.status

            def active():
                result = status()
                result["links"]["nav"] = result["release"]
                return result

            with patch.object(self.server, "status", active):
                result = wireless.deploy(self.peer, self.cipher, "nav", [manifest, code, binary])
            self.assertEqual(launch.call_count, 1)
            self.assertEqual(self.peer.ops.count("chunk"), 5)
            self.assertEqual(list(self.server.respond(self.peer.last)), [])
            self.assertEqual(result["release"], "nav-" + device.digest(manifest)[:16])
            self.assertEqual((self.root / result["release"] / code.name).read_bytes(), code.read_bytes())
            self.assertEqual(wireless.deploy(self.peer, self.cipher, "status", ())["token"], result["token"])
            self.assertIsNone(self.peer.receive)

    def test_reject_wrong_pairing_paths_and_corruption(self):
        packet = wire.seal(wire.AESGCM(os.urandom(32)), wire.DEPLOY_COMMAND, bytes(16) + b'{"op":"open"}')
        self.assertEqual(list(self.server.respond(packet)), [])
        link = Wireless(self.peer, self.cipher, wire.DEPLOY_COMMAND, wire.DEPLOY_REPLY)
        self.peer.subscribe(USLAM_REPORT, link.receive)
        link.open()
        with self.assertRaises(ValueError):
            link("begin", action="install", files={"../x": "0"*64})
        link("begin", action="install", files={"a": hashlib.sha256(b"ok").hexdigest()})
        link("chunk", name="a", pos=0, block="YQ==")
        with patch.object(device.subprocess, "Popen") as launch:
            with self.assertRaises(ValueError):
                link("commit", action="install", token="a"*32)
            launch.assert_not_called()
        self.assertFalse((self.root / "current").exists())

    def test_disconnect_before_commit_and_failed_rollback(self):
        self.peer.is_connected = False
        self.peer.drop.add("open")
        with self.assertRaises(ConnectionError):
            wireless.deploy(self.peer, self.cipher, "rollback", ())
        self.assertIsNone(self.server.process)
        self.peer.is_connected = True
        with patch.object(device.subprocess, "Popen") as launch:
            launch.return_value.poll.return_value = 1
            with self.assertRaisesRegex(RuntimeError, "Installation failed"):
                wireless.deploy(self.peer, self.cipher, "nav-rollback", ())
            self.assertEqual(launch.call_args.args[0][-1], device.actions.NAV_ROLLBACK)
