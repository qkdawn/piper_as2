"""Read-only WebRTC integration, with no network or robot required."""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
try:
    import webrtc_server as rtc
    import as2_config
except ModuleNotFoundError as exc:
    if exc.name not in {"unitree_webrtc_sdk", "unitree_webrtc_connect"}:
        raise
    raise unittest.SkipTest("Optional WebRTC packages not installed")


class LocalConnectionTests(unittest.TestCase):
    def test_control_ice_prefers_the_target_per_media_and_keeps_unmatched_candidates(self):
        from as2_webrtc.lan import prefer_address
        def section(host, other):
            return ("m=application 5000 UDP/DTLS/SCTP webrtc-datachannel\r\n"
                    f"c=IN IP4 {other}\r\n"
                    f"a=candidate:1 1 udp 100 {other} 5000 typ host\r\n"
                    f"a=candidate:2 1 udp 99 {host} 5001 typ host\r\n"
                    "a=end-of-candidates\r\n")
        robot, local = "192.168.1.96", "192.168.1.89"
        local_sdp = section(local, "192.168.123.99")
        remote_sdp = section(robot, "169.254.36.226")
        other = section("10.0.0.1", "10.0.0.2")
        self.assertEqual(prefer_address(other, robot), other)
        self.assertTrue(prefer_address(remote_sdp + other, robot).endswith(other))
        incomplete = remote_sdp + "a=candidate:3 2 udp 89 10.0.0.1 5002 typ host\r\n"
        self.assertEqual(prefer_address(incomplete, robot), incomplete)
        extended = remote_sdp.replace("5001 typ host", "5001 typ host generation 0 network-id 3")
        extended = extended.replace("5000 UDP", "9 UDP").replace("IP4 169.254.36.226", "IP4 0.0.0.0")
        expected = "".join(line for line in extended.splitlines(True) if "169.254." not in line)
        self.assertEqual(prefer_address(extended, robot), expected)
        malformed = remote_sdp.replace("5001 typ", "invalid typ")
        self.assertEqual(prefer_address(malformed, robot), malformed)
        # Exercise the SDK's actual connection lifecycle with only its network driver mocked.
        exchange = AsyncMock(return_value=json.dumps({"sdp": remote_sdp, "type": "answer"}))
        conn = rtc.RobotConnection(ip=robot, method="LocalSTA", robot="As2")
        conn.prefer_control_lan = True
        conn.control_source = local
        with patch("unitree_webrtc_sdk.core.connection.UnitreeWebRTCConnection") as factory:
            driver = factory.return_value
            driver.get_answer_from_local_peer = exchange
            driver.datachannel.wait_datachannel_open = AsyncMock()
            driver.connect = driver.disconnect = AsyncMock()
            conn.connect()
            try:
                pc = SimpleNamespace(localDescription=SimpleNamespace(sdp=local_sdp, type="offer"))
                answer = json.loads(asyncio.run(driver.get_answer_from_local_peer(pc, robot)))
                self.assertNotIn("169.254.", answer["sdp"])
                self.assertIn("m=application 5001 ", answer["sdp"])
                self.assertIn("c=IN IP4 " + robot, answer["sdp"])
                self.assertNotIn("192.168.123.99", exchange.call_args.args[0].localDescription.sdp)
                self.assertEqual(pc.localDescription.sdp, local_sdp)
                exchange.return_value = '{"sdp":"reject"}'
                self.assertEqual(json.loads(asyncio.run(driver.get_answer_from_local_peer(pc, robot)))["sdp"], "reject")
            finally:
                conn.close()

    def test_env_key_is_local_and_bound_to_the_configured_ip(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = Path(tmp) / ".env"
            with patch.object(as2_config, "ENV_FILE", env):
                self.assertEqual(as2_config.local_device(), ("", ""))
                ip = "192.168.1.70"
                for key in ("", "invalid", "a"*32, "b"*32):
                    env.write_text(f'UNITREE_ROBOT_IP={ip}\nUNITREE_AES_KEY="{key}"\n', encoding="utf-8-sig")
                    self.assertEqual(as2_config.key_for_ip(ip), key if len(key) == 32 else "")
                    self.assertEqual(as2_config.key_for_ip("192.168.1.71"), "")
                with patch.object(rtc, "check_signaling"), patch.object(rtc, "RobotConnection") as robot, \
                        patch.object(rtc, "VideoClient"), patch.object(rtc, "SportClient"):
                    session = rtc.Session()
                    session.connect(ip, "")
                    self.assertEqual(robot.call_args.kwargs["aes_key"], "b"*32)
                    self.assertNotIn("b"*32, str(session.status()))
                    session.close()
                    session.connect(ip, "c"*32)
                    self.assertEqual(robot.call_args.kwargs["aes_key"], "c"*32)
                    session.close()

    @patch.object(rtc.socket, "socket")
    def test_selected_interface_and_exact_numeric_serial(self, factory):
        sock = factory.return_value.__enter__.return_value
        peer = ("192.168.1.74", 10131)
        sock.recvfrom.side_effect = [
            (b"malformed", peer),
            (b'{"sn":"999999","ip":"192.168.1.7"}', peer),
            (b'{"sn":"12345678912345678"}', peer),
        ]
        self.assertEqual(rtc.robot_address("12345678912345678", "192.168.1.89"), peer[0])
        sock.setsockopt.assert_any_call(rtc.socket.IPPROTO_IP, rtc.socket.IP_MULTICAST_IF,
                                        rtc.socket.inet_aton("192.168.1.89"))
        for call in sock.sendto.call_args_list:
            self.assertEqual(rtc.json.loads(call.args[0])["sn"], "12345678912345678")

    @patch.object(rtc.socket, "socket")
    def test_no_response_does_not_fall_back_to_virtual_adapter(self, factory):
        factory.return_value.__enter__.return_value.recvfrom.side_effect = TimeoutError()
        with patch.object(rtc, "discover_ip_sn") as fallback, self.assertRaises(rtc.InputError):
            rtc.robot_address("12345678912345678", "192.168.1.89")
        fallback.assert_not_called()

    def test_match_serial_number_only(self):
        with patch.object(rtc, "discover_ip_sn", return_value={"ABC123": "192.168.1.70"}) as discover:
            self.assertEqual(rtc.robot_address("ABC123"), "192.168.1.70")
            discover.assert_called_once_with(device_type="As2", sn="ABC123")
            with self.assertRaises(rtc.InputError):
                rtc.robot_address("ABC124")

    def test_no_bad_destinations_or_passwords(self):
        for address in ["127.0.0.1", "203.0.113.1", "http://example.org", ""]:
            with self.assertRaises(rtc.InputError):
                rtc.robot_address(address)
        with self.assertRaises(rtc.InputError):
            rtc.Session().connect("192.168.1.75", "invalid")

    @patch.object(rtc, "HTTPConnection")
    def test_tcp_alone_does_not_prove_webrtc(self, http):
        response = http.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = b"not a signaling response"
        with self.assertRaises(rtc.InputError):
            rtc.check_signaling("192.168.1.70")
        http.return_value.close.assert_called_once()

    @patch.object(rtc, "check_signaling")
    @patch.object(rtc, "RobotConnection")
    @patch.object(rtc, "SportClient")
    @patch.object(rtc, "VideoClient")
    def test_status_and_snapshot(self, video, sport, connection, check):
        session = rtc.Session()
        session.connect("192.168.1.70", "a" * 32)
        conn = connection.return_value
        connection.assert_called_once_with(ip="192.168.1.70", robot="As2", method="LocalSTA", aes_key="a"*32)
        conn.ip = "192.168.1.70"
        sport.return_value.GetState.return_value = 0, {"fsm_id": "3", "fsm_name": "NORMAL_WALK"}
        self.assertEqual(session.status()["fsm"], 3)
        video.return_value.GetImageSample.assert_not_called()
        jpeg = bytes([255, 216, 255, 217])
        video.return_value.GetImageSample.return_value = (0, jpeg)
        self.assertEqual(session.camera.frame(), jpeg)
        session.close()
        conn.close.assert_called_once()
        self.assertEqual(session.status(), {"connected": False})

    @patch.object(rtc, "check_signaling")
    @patch.object(rtc, "RobotConnection")
    def test_failed_connection_is_closed(self, connection, check):
        session = rtc.Session()
        connection.return_value.connect.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            session.connect("192.168.1.70", "a"*32)
        connection.return_value.close.assert_called_once()
        self.assertFalse(session.status()["connected"])
