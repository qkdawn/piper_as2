"""Exercise the actual SDK serializers and blocking wrappers, without a network."""
import asyncio
import inspect
import itertools
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
try:
    from unitree_webrtc_sdk.core.runtime import background_loop
    from as2_webrtc import AsyncAudioClient, AsyncSportClient, AudioClient, SportClient
except ModuleNotFoundError as exc:
    if exc.name not in {"unitree_webrtc_sdk", "unitree_webrtc_connect"}:
        raise
    raise unittest.SkipTest("Optional WebRTC packages not installed")


# SDK2 b7fec602, include both WebRTC spellings of the aliases.
SPORT = {
    "Damp": (1001, ()), "BalanceStand": (1002, ()), "StopMove": (1003, ()),
    "StandUp": (1004, ()), "StandDown": (1005, ()), "RecoveryStand": (1006, ()),
    "Euler": (1007, (0, 0, 0)), "Move": (1008, (0, 0, 0)),
    "BodyPosition": (1009, (0.01, -0.02, 0.03, -0.04)), "SwitchGait": (1011, (0,)),
    "BodyHeight": (1013, (0.3,)), "SpeedLevel": (1015, (0,)),
    "LeftSideGait": (1016, (False,)), "RightSideGait": (1017, (False,)),
    "HandStand": (1018, (False,)), "BipedStand": (1019, (False,)),
    "FrontFlip": (1020, ()), "BackFlip": (1021, ()), "Greeting": (1022, ()),
    "Heart": (1023, ()), "Content": (1024, ()), "Dance1": (1025, ()),
    "Dance2": (1026, ()), "Handshake": (1027, ()), "HandShake": (1027, ()),
    "Stretch": (1028, ()), "Sit": (1029, (False,)), "FrontJump": (1030, ()),
    "PushUp": (1031, ()), "UpJump": (1032, ()), "GetState": (1034, ()),
    "SetAutoRecovery": (1040, (True,)), "SetAutoRecover": (1040, (True,)),
    "SwitchJoystick": (1041, (True,)),
}
AUDIO = {
    "TtsMaker": (1001, ("test", 1)), "PlayStop": (1004, ("app",)),
    "PlayStream": (1003, ("app", "stream", b"\x00\xff")),
    "GetVolume": (1005, ()), "SetVolume": (1006, (15,)),
    "LedControl": (1010, (1, 2, 3)),
}


class FakeConnection:
    request_timeout = 2
    code = 0

    def __init__(self):
        self.loop = background_loop()
        self.next_request_id = itertools.count(1).__next__
        self.sent = []
        self.is_connected = True
        self.raw = Mock()
        self.raw.pc.getTransceivers.return_value = [
            Mock(kind="audio", stopped=False, currentDirection="sendrecv", sender=Mock(track=None))]
        self.add_track = Mock()

    def publish_request_noreply(self, topic, packet):
        self.sent.append((topic, packet))

    async def request(self, topic, packet, timeout):
        self.sent.append((topic, packet))
        if self.code is None:
            raise asyncio.TimeoutError
        return {"data": {"header": {"identity": packet["header"]["identity"],
                                    "status": {"code": self.code}}, "data": "{}"}}


class SDKTest(unittest.TestCase):
    def test_blocking_and_async_contracts(self):
        for blocking, async_type, methods, service, version in (
            (SportClient, AsyncSportClient, SPORT, "sport", "1.0.0.1"),
            (AudioClient, AsyncAudioClient, AUDIO, "voice", "1.0.0.0"),
        ):
            for cls in (blocking, async_type):
                conn = FakeConnection()
                client = cls(connection=conn)
                client.Init()
                self.assertEqual(client.GetApiVersion(), version)
                for name, (api, args) in methods.items():
                    with self.subTest(client=cls.__name__, name=name):
                        self.assertTrue(client.IsApiRegistered(api))
                        method = getattr(client, name)
                        self.assertEqual(inspect.iscoroutinefunction(method),
                                         cls is async_type and name != "Move")
                        result = method(*args)
                        if inspect.isawaitable(result):
                            result = asyncio.run(result)
                        self.assertEqual(result, (0, {}) if name in ("GetState", "GetVolume") else 0)
                        if name == "PlayStream":
                            conn.add_track.assert_called_once()
                            self.assertFalse(conn.sent)
                            continue
                        self.assertEqual(len(conn.sent), 1)
                        topic, packet = conn.sent.pop()
                        self.assertEqual(topic, f"rt/api/{service}/request")
                        self.assertEqual(packet["header"]["identity"]["api_id"], api)
                        self.assertEqual(packet["header"]["policy"], {
                            "priority": int(name in ("StopMove", "Damp")), "noreply": name == "Move"})
                        self.assertEqual(packet["binary"], [])
                        param = json.loads(packet["parameter"])
                        if not args:
                            self.assertEqual(param, {})
                        if name == "BodyPosition":
                            self.assertEqual(param, {"x": 0.01, "y": -0.02, "z": 0.03, "yaw": -0.04})
                        if api == 1040:
                            self.assertEqual(param, {"data": 1})

    def test_errors_and_no_retry(self):
        conn = FakeConnection()
        sport = SportClient(conn)
        self.assertEqual(sport.BodyPosition(0, 0, 0, 0), 3103)
        sport.Init()
        for bad in (float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                sport.BodyPosition(0, 0, bad, 0)
        self.assertFalse(conn.sent)
        for code in (-1, 3203, None):
            conn.code = code
            self.assertEqual(sport.BodyPosition(0, 0, 0, 0), 3104 if code is None else code)
            self.assertEqual(len(conn.sent), 1)
            self.assertEqual(conn.sent.pop()[1]["header"]["identity"]["api_id"], 1009)
