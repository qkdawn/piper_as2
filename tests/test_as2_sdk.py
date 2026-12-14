"""Exercise the actual SDK serializers and blocking wrappers, without a network."""
import asyncio
import inspect
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
try:
    from as2_webrtc import AsyncAudioClient, AsyncSportClient, AudioClient, SportClient
except ModuleNotFoundError as exc:
    if exc.name not in {"unitree_webrtc_sdk", "unitree_webrtc_connect"}:
        raise
    raise unittest.SkipTest("Optional WebRTC packages not installed")


from tests.as2_fixture import SPORT, AUDIO, FakeAS2


class SDKTest(unittest.TestCase):
    def test_blocking_and_async_contracts(self):
        for blocking, async_type, methods, service, version in (
            (SportClient, AsyncSportClient, SPORT, "sport", "1.0.0.1"),
            (AudioClient, AsyncAudioClient, AUDIO, "voice", "1.0.0.0"),
        ):
            for cls in (blocking, async_type):
                conn = FakeAS2()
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
                        self.assertEqual(len(conn.sent), 1)
                        _, packet = conn.sent[0]
                        param = conn.parameters(self, api, service)
                        self.assertEqual(packet["header"]["policy"], {
                            "priority": int(name in ("StopMove", "Damp")), "noreply": name == "Move"})
                        self.assertEqual(packet["binary"], [])
                        if not args:
                            self.assertEqual(param, {})
                        if name == "BodyPosition":
                            self.assertEqual(param, {"x": 0.01, "y": -0.02, "z": 0.03, "yaw": -0.04})
                        if api == 1040:
                            self.assertEqual(param, {"data": 1})

    def test_errors_and_no_retry(self):
        conn = FakeAS2()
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
