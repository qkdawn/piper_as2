"""Read-only WebRTC integration, with no network or robot required."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
try:
    import webrtc_server as rtc
    import as2_config
    import browser_rtc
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
        malformed = remote_sdp.replace("5001 typ", "65536 typ")
        self.assertEqual(prefer_address(malformed, robot), malformed)
        self.assertEqual(prefer_address(remote_sdp, robot), remote_sdp.replace(
            "a=candidate:1 1 udp 100 169.254.36.226 5000 typ host\r\n", ""
        ).replace("169.254.36.226", robot).replace("5000", "5001"))
        with patch.object(browser_rtc, "send_sdp_to_local_peer", return_value=json.dumps({"sdp":"v=0\r\n"+remote_sdp})) as send:
            reply = browser_rtc.answer(dict(sdp="v=0\r\n"+local_sdp, target=robot, source=local, key="a"*32))
            self.assertNotIn("169.254.", reply["answer"]["sdp"])
            self.assertNotIn("192.168.123.99", send.call_args.args[1])
            self.assertNotIn("a"*32, str(reply))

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
            browser_rtc.answer(dict(sdp="v=0\r\nm=application 9", target="192.168.1.75", key="invalid"))

    @patch.object(rtc, "HTTPConnection")
    def test_tcp_alone_does_not_prove_webrtc(self, http):
        response = http.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = b"not a signaling response"
        with self.assertRaises(rtc.InputError):
            rtc.check_signaling("192.168.1.70")
        http.return_value.close.assert_called_once()

    @patch.object(rtc, "SportClient")
    @patch.object(rtc, "VideoClient")
    def test_status_and_snapshot(self, video, sport):
        session = rtc.Session()
        conn = Mock(ip="192.168.1.70", is_connected=True)
        session.attach(conn)
        sport.return_value.GetState.return_value = 0, {"fsm_id": "3", "fsm_name": "NORMAL_WALK"}
        self.assertEqual(session.status()["fsm"], 3)
        video.return_value.GetImageSample.assert_not_called()
        jpeg = bytes([255, 216, 255, 217])
        video.return_value.GetImageSample.return_value = (0, jpeg)
        self.assertEqual(session.camera.frame(), jpeg)
        session.close()
        conn.close.assert_called_once()
        self.assertEqual(session.status(), {"connected": False})
