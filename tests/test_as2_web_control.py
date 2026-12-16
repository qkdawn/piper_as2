"""Exercise AS2 web operations without importing an SDK or reaching a robot."""

from pathlib import Path
import sys
from threading import Event, Thread
import time
import unittest
from unittest.mock import AsyncMock

from starlette.requests import Request


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
from as2_control import Control, HOLD_SECONDS
from local_http import read_body
from server import make_control_server
from as2_demo import SimulatedSport
from tests.as2_fixture import LoopbackCase


class LocalRequestTest(unittest.IsolatedAsyncioTestCase):
    async def test_requires_one_bounded_complete_body(self):
        headers = [(b"content-length", b"2")]
        scope = {"type": "http", "headers": headers}
        receive = AsyncMock(return_value={"type": "http.request", "body": b"{}"})
        with self.assertRaises(ValueError):
            await read_body(Request(scope, receive), 1)
        receive.assert_not_called()
        self.assertEqual(await read_body(Request(scope, receive), 2), b"{}")
        receive.return_value = {"type": "http.request", "body": b"{"}
        with self.assertRaises(ValueError):
            await read_body(Request(scope, receive), 2)
        receive.reset_mock()
        with self.assertRaises(ValueError):
            await read_body(Request({**scope, "headers": headers * 2}, receive), 2)
        receive.assert_not_called()


class RecordedSport(SimulatedSport):
    """Use the console simulator, with deterministic delays and failure injection."""
    fail = None

    def __init__(self):
        super().__init__()
        self.calls = []
        self.progress = 0
        self.status_entered, self.status_permitted = Event(), Event()
        self.status_permitted.set()

    def GetState(self, result):
        self.status_entered.set()
        if not self.status_permitted.wait(1):
            return -1
        super().GetState(result)
        result.update(fsm_id=str(self.mode), process_state=str(self.progress), speed_level=str(self.speed))
        return 0

    def __getattr__(self, method):
        simulate = super().__getattr__(method)

        def command(*args):
            self.calls.append((method, args, time.monotonic()))
            return -1 if method == self.fail else simulate(*args)

        return command


class WebControlTests(LoopbackCase):
    def setUp(self):
        self.sdk = RecordedSport()
        self.control = Control("test-interface", lambda _: self.sdk)
        self.addCleanup(self.control.close)

    def test_each_fixed_action_invokes_its_official_sdk_method(self):
        cases = (
            ("stand-up", 1, "StandUp", (), True),
            ("stand-down", 2, "StandDown", (), True),
            ("balance-stand", 2, "BalanceStand", (), True),
            ("recovery-stand", 0, "RecoveryStand", (), True),
            ("damp", 1, "Damp", (), True),
            ("raise-body", 3, "BodyHeight", (0.34,), False),
            ("lower-body", 3, "BodyHeight", (0.30,), False),
            ("roll-left", 3, "Euler", (-0.08, 0.0, 0.0), False),
            ("roll-right", 3, "Euler", (0.08, 0.0, 0.0), False),
            ("pitch-up", 3, "Euler", (0.0, -0.08, 0.0), False),
            ("pitch-down", 3, "Euler", (0.0, 0.08, 0.0), False),
            ("yaw-left", 3, "Euler", (0.0, 0.0, 0.08), False),
            ("yaw-right", 3, "Euler", (0.0, 0.0, -0.08), False),
            ("body-forward", 3, "BodyPosition", (0.03, 0.0, 0.0, 0.0), False),
            ("body-back", 3, "BodyPosition", (-0.03, 0.0, 0.0, 0.0), False),
            ("body-left", 3, "BodyPosition", (0.0, 0.03, 0.0, 0.0), False),
            ("body-right", 3, "BodyPosition", (0.0, -0.03, 0.0, 0.0), False),
            ("body-reset", 14, "BalanceStand", (), True),
            ("gait-walk", 4, "SwitchGait", (0,), True),
            ("gait-run", 3, "SwitchGait", (1,), True),
            ("gait-climb", 3, "SwitchGait", (2,), True),
            ("speed-low", 3, "SpeedLevel", (0,), True),
            ("speed-high", 3, "SpeedLevel", (1,), True),
            ("stop", 3, "StopMove", (), False),
        )
        for action, mode, method, args, confirmed in cases:
            with self.subTest(action=action):
                self.sdk.mode = mode
                self.sdk.calls.clear()
                code, result = self.control.command(action)
                self.assertEqual(code, 200, result)
                self.assertIs(result["confirmed"], confirmed)
                self.assertEqual([(m, a) for m, a, _ in self.sdk.calls], [(method, args)])

    def wait_for_stop(self):
        deadline = time.monotonic() + 1
        while time.monotonic() < deadline:
            if self.sdk.calls and self.sdk.calls[-1][0] == "StopMove":
                return self.sdk.calls[-1][2]
            time.sleep(0.01)
        self.fail("watchdog did not issue StopMove")

    def test_each_jog_uses_fixed_sign_and_stops_after_tap(self):
        self.sdk.mode = 3
        cases = (
            ("forward", (0.12, 0.0, 0.0)), ("back", (-0.12, 0.0, 0.0)),
            ("left", (0.0, 0.08, 0.0)), ("right", (0.0, -0.08, 0.0)),
            ("turn-left", (0.0, 0.0, 0.25)), ("turn-right", (0.0, 0.0, -0.25)),
        )
        for i, (direction, expected) in enumerate(cases):
            with self.subTest(direction=direction):
                self.sdk.calls.clear()
                token = "token-{:03d}".format(i)
                code, result = self.control.jog(direction, "tap", token)
                self.assertEqual(code, 200, result)
                self.assertIs(result["confirmed"], False)
                self.assertEqual(result["allowed"], ["stop"])
                first_move = self.sdk.calls[0][2]
                self.assertLess(self.wait_for_stop() - first_move, HOLD_SECONDS)
                self.assertTrue(all(args == expected for method, args, _ in self.sdk.calls if method == "Move"))
                self.assertEqual(self.control.jog(direction, "renew", token)[0], 409)

    def test_hold_requires_matching_token_and_expires_without_renewal(self):
        self.sdk.mode = 3
        self.assertEqual(self.control.jog("forward", "start", "token-123")[0], 200)
        first_move = self.sdk.calls[0][2]
        self.assertEqual(self.control.jog("left", "start", "token-456")[0], 409)
        self.assertEqual(self.control.jog("left", "renew", "token-123")[0], 409)
        self.assertEqual(self.control.command("damp")[0], 409)
        # Miss two ticks deliberately. The watchdog must skip them, not send a burst.
        with self.control._sdk:
            time.sleep(2 * self.control.move_interval)
        self.assertEqual(self.control.jog("forward", "renew", "token-123")[0], 200)
        stopped = self.wait_for_stop()
        moves = [at for method, _, at in self.sdk.calls if method == "Move"]
        self.assertGreaterEqual(len(moves), 3)
        self.assertGreaterEqual(moves[2] - moves[1], self.control.move_interval / 2)
        self.assertGreaterEqual(stopped - first_move, HOLD_SECONDS)
        self.assertLess(stopped - first_move, 0.85)
        self.assertEqual(self.control.jog("forward", "start", "token-123")[0], 409)

    def test_release_overtaking_a_pending_jog_cancels_first_move(self):
        self.sdk.mode = 3
        self.sdk.status_permitted.clear()
        replies = []
        starting = Thread(target=lambda: replies.append(self.control.jog("forward", "start", "token-789")))
        starting.start()
        try:
            self.assertTrue(self.sdk.status_entered.wait(1))
            self.assertEqual(self.control.jog("forward", "stop", "token-789")[0], 200)
        finally:
            self.sdk.status_permitted.set()
            starting.join(1)
        self.assertEqual(replies[0][0], 409)
        self.assertEqual(self.sdk.calls, [])

    def test_invalid_state_or_rejected_move_never_repeats_move(self):
        self.assertEqual(self.control.jog("forward", "tap", "token-down")[0], 409)
        self.sdk.mode = 2
        self.assertEqual(self.control.command("damp")[0], 409)
        self.sdk.mode = 3
        self.sdk.progress = 1
        self.assertEqual(self.control.command("gait-run")[0], 409)
        self.assertEqual(self.sdk.calls, [])
        self.sdk.progress = 0
        self.sdk.fail = "Move"
        self.assertEqual(self.control.jog("forward", "start", "token-fail")[0], 502)
        self.wait_for_stop()
        self.assertEqual([m for m, _, _ in self.sdk.calls], ["Move", "StopMove"])

    def test_failed_stop_requires_fresh_idle_read_to_reopen_controls(self):
        def fresh_status():
            deadline = time.monotonic() + 1
            while time.monotonic() < deadline:
                code, state = self.control.status()
                if code != 409:
                    return code, state
                time.sleep(0.01)
            self.fail("status blocked while recovering from StopMove failure")

        self.sdk.fail = "StopMove"
        self.sdk.mode = 3
        code, stopped = self.control.command("stop")
        self.assertEqual(code, 502)
        self.assertIs(stopped["acknowledged"], False)
        for mode, progress, command in [(3, 0, "stand-down"), (1, 1, "stand-up")]:
            self.sdk.mode, self.sdk.progress = mode, progress
            code, status = fresh_status()
            self.assertEqual(code, 200)
            self.assertEqual(status["allowed"], ["stop"])
            self.assertEqual(self.control.command(command)[0], 409)
        self.sdk.progress = 0
        code, grounded = fresh_status()
        self.assertEqual(code, 200)
        self.assertIn("stand-up", grounded["allowed"])
        self.assertNotIn("acknowledged", grounded)
        self.assertEqual(self.control.command("stand-up")[0], 200)

    def test_http_guardrails_reject_unsafe_requests(self):
        self.serve(make_control_server(0))
        self.app.control = self.control
        self.assertEqual(self.request("/api/ui"), {"entry": "onboard", "dashboard": False})
        self.assert_control_boundary()
        self.request("/api/jog/forward", {"phase": "tap", "token": "valid-token"}, expected=400,
                     **{"Content-Type": "text/plain"})
        self.request("/api/jog/forward", {"phase": "tap", "token": 123}, expected=400)
        self.request("/api/jog/forward", {"phase": "tap", "token": "valid-token",
                                          "speeds": [.21, .14, .3]}, expected=400)
        self.assertEqual(self.sdk.calls, [])
        self.request("/api/posture/stand-up", {})
        self.assertEqual([m for m, _, _ in self.sdk.calls], ["StandUp"])
