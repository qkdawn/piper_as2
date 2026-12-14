import importlib.metadata
import json
import re
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
try:
    if importlib.metadata.version("cyclonedds") != "0.10.2" or not (ROOT / ".cache/sdk2py").exists():
        raise unittest.SkipTest("Use the dedicated DDS 3.10 environment")
except importlib.metadata.PackageNotFoundError:
    raise unittest.SkipTest("Use the dedicated DDS 3.10 environment")
sys.path.insert(0, str(ROOT / "web"))
import numpy as np
from rosbags.rosbag2 import Reader, Writer
from sensors.collector import CdrSource, NORMAL, locators
from sensors.console import Center, topic_rows
from sensors.quality import Metric, validity
from sensors.record import capacity, RESERVE
from sensors.replay import DATA, recording, preview_cloud
from sensors.relay import SENSORS, local_topic, pack, unpack, LOCAL_XML, LOCAL_DOMAIN
from sensors.schema import CLOUD, ROBOT, ROS
from sensors.standard import standard_messages
from sensors.transport import config
from sensors.adapters import BridgeSource, RECORDABLE


class SensorTests(unittest.TestCase):
    def test_wifi_discovery_translates_only_metadata_on_local_announcements(self):
        import socket
        import struct
        from sensors.wireless import WirelessDiscovery, unicast_fields

        local, internal, robot = "192.168.1.89", "192.168.123.161", "192.168.1.96"
        def announcement(ip, port):
            params = b"".join(struct.pack("<HHII12x4s", pid, 24, 1, port, socket.inet_aton(ip))
                              for pid in (0x31, 0x32))
            return (b"RTPS" + bytes(16) + bytes.fromhex("150500000000100000000000000100c2")
                    + bytes(8) + bytes.fromhex("00030000") + params + bytes.fromhex("01000000"))

        with patch("sensors.wireless.socket.socket") as factory:
            sock = factory.return_value
            sock.getsockname.return_value = (local, 50000)
            discovery = WirelessDiscovery(local, robot, [internal + ":51001"])
            data = announcement(local, 50001)
            sock.recvfrom.side_effect = [
                (data, (local, 50002)),
                (announcement(internal, 51001), (internal, 51002)),
                (announcement(internal, 51003), (internal, 51004)),
                (data, ("192.168.1.55", 51002)), BlockingIOError()]
            discovery.step()
            outbound, inbound = sock.sendto.call_args_list
            self.assertEqual(outbound.args[1], (robot, 51001))
            self.assertEqual([p for _, _, p, _ in unicast_fields(outbound.args[0])], [50001, 50000])
            self.assertEqual(inbound.args, (announcement(robot, 51001), (local, 50001)))
            self.assertFalse(list(unicast_fields(data[:53])))

    def test_wifi_reader_recovers_from_jitter_but_backs_off_during_backlog(self):
        from sensors.collector import Capture, LASER_IMU
        with patch("sensors.collector.DDS") as factory, patch("sensors.collector.time.perf_counter") as now:
            dds = factory.return_value
            dds.active = {}
            dds.readers = {CLOUD: object()}
            now.return_value = 10
            capture = Capture("192.168.1.89", "peer", [], {CLOUD, LASER_IMU}, wireless_robot="192.168.1.96")
            capture.metrics[CLOUD].last = 9.9
            imu = capture.metrics[LASER_IMU]
            imu.last, imu.lag = 10, .25
            capture.step()
            dds.select.assert_called_with({LASER_IMU})
            dds.readers = {}
            now.return_value = 10.6
            capture.step()
            self.assertGreater(capture.resume_at, 10.6)
            now.return_value = 11.1
            imu.last, imu.lag = 11.1, .9
            capture.step()
            self.assertGreater(capture.resume_at, 11.1)
            now.return_value = 11.4
            imu.last, imu.lag = 11.4, .25
            capture.step()
            dds.select.assert_called_with({LASER_IMU, CLOUD})

    def test_wireless_bridge_does_not_require_a_windows_route(self):
        from sensors.console import bridge_checks
        with patch("sensors.console.interface_for", return_value="WLAN"), patch(
                "sensors.console.check_wifi_route", side_effect=AssertionError):
            checks = bridge_checks(["--robot", "192.168.1.96"], {"wifi": {"ip": "192.168.1.89"}})
            self.assertEqual(checks["无线设备"], "")
            self.assertNotIn("无线 DDS 路由", checks)

    def test_foxy_dds_types_match_original_wire_identifiers(self):
        from sensors import schema
        expected = {
            schema.Imu_: "29bff905feca0421fc4f4e2464d8",
            schema.JointState_: "23d58e12509dc1052cb7a79e165d",
            schema.LaserScan_: "0cc79155f5a55e9285932e80e7f0",
            schema.Transform_: "9c59989248b53543245e23a88b64",
            schema.TransformStamped_: "10fe79ccc5ad30dbc3640a831098",
            schema.TFMessage_: "2c0875ed509a9593d8afef28ccb2",
        }
        for cls, original in expected.items():
            with self.subTest(topic_type=cls.__name__):
                self.assertEqual(cls.__idl__.get_type_id().value.hex(), original)

    def test_preview_rate_limit_does_not_drop_recorded_frames(self):
        source = CdrSource()
        recorded = []
        source.on_cdr = lambda *frame: recorded.append(frame)
        topic = "rt/lowstate"
        with patch("sensors.collector.decode", return_value={"tick": 1}) as decode:
            for index, now in enumerate((1, 1.005, 1.025)):
                source.consume(topic, bytes([index]), now, index)
        self.assertEqual(recorded, [(topic, bytes([i]), i) for i in range(3)])
        self.assertEqual(decode.call_count, 2)
        self.assertEqual(source.metrics[topic].n, 3)
        self.assertEqual(source.metrics[topic].bad, 0)

    def test_topic_metadata_preserves_transport_specific_visibility(self):
        from sensors.adapters import RTCSource, VIDEO_KEY
        from sensors.collector import Capture
        from sensors.schema import name

        dds = Capture.__new__(Capture)
        dds.observed = {CLOUD: [dict(type=name(ROBOT[CLOUD]), process="lidar", qos="best", locators=["local"])]}
        dds.dds = SimpleNamespace(active={}, errors={CLOUD: "offline"})
        rows, _, _ = topic_rows(dds, set(), False, {}, 1)
        self.assertFalse(rows[0]["visible"])
        self.assertTrue(rows[0]["recordable"])
        self.assertEqual(rows[0]["error"], "offline")

        rtc = RTCSource.__new__(RTCSource)
        rtc.origin = "camera"
        rows, _, _ = topic_rows(rtc, set(), False, {}, 1)
        self.assertTrue(all(not r["recordable"] and r["visible"] is None for r in rows))
        self.assertEqual(next(r["type"] for r in rows if r["topic"] == VIDEO_KEY), "H264 / JPEG")

        bridge = BridgeSource.__new__(BridgeSource)
        bridge.origin, bridge.kind, bridge.namespace = "local", "dds", "as2"
        rows, _, _ = topic_rows(bridge, {CLOUD}, True, {"publishers": dds.observed}, 1)
        scan = next(r for r in rows if r["topic"] == CLOUD)
        self.assertTrue(scan["visible"])
        self.assertFalse(scan["selected"])
        self.assertEqual(scan["publishers"], ["lidar"])

    def test_reference_map_checks_digest_and_xyz_layout(self):
        import hashlib
        from sensors.local_map import encode_map, read_reference_map

        with TemporaryDirectory() as directory:
            folder = Path(directory)
            path = folder / "map.ply"
            points = [[1, -2, 3.5]]
            raw = encode_map(points)
            path.write_bytes(raw)
            meta = dict(map_points=1, map_sha256=hashlib.sha256(raw).hexdigest())
            self.assertEqual(read_reference_map(folder, meta).tolist(), points)
            for invalid in (raw[:-1], raw.replace(b"float x", b"float z")):
                path.write_bytes(invalid)
                with self.assertRaisesRegex(ValueError, "checksum"):
                    read_reference_map(folder, meta)
                with self.assertRaisesRegex(ValueError, "XYZ"):
                    read_reference_map(folder, dict(meta, map_sha256=hashlib.sha256(invalid).hexdigest()))

    def test_bridge_body_profile_restricts_upstream_and_preserves_normal_settings(self):
        options = {"bridge": {"managed": ["--ip", "192.168.1.89"]}}
        center = Center(options)
        with patch.object(center, "_run") as run:
            center.start("bridge", True)
            center.thread.join(1)
            self.assertEqual(center.selected, {"rt/lf/sportmodestate", "rt/lf/lowstate"})
            self.assertEqual(run.call_args.args[1]["managed"][-3:],
                             ["--topics", "rt/lf/lowstate", "rt/lf/sportmodestate"])
            self.assertNotIn("--topics", options["bridge"]["managed"])
        with self.assertRaises(ValueError):
            Center({"wired": {}}).start("wired", True)

    def test_lidar_requires_continuous_cloud_and_imu_but_not_battery(self):
        from sensors.console import stream_health
        from sensors.collector import LASER_IMU
        cloud = dict(topic=CLOUD, frames=2, valid_run=2, fresh=True, sample={"valid_points": 500})
        imu = dict(topic=LASER_IMU, frames=2, valid_run=2, fresh=True)
        wanted = {CLOUD, LASER_IMU, "rt/lf/bmsstate"}
        self.assertTrue(stream_health([imu], wanted, False)["雷达点云"])
        self.assertFalse(any(stream_health([cloud, imu], wanted, False).values()))
        for update in (dict(fresh=False), dict(valid_run=1), dict(sample={"valid_points": 0})):
            self.assertTrue(stream_health([dict(cloud, **update), imu], wanted, False)["雷达点云"])
        self.assertEqual(stream_health([imu], {LASER_IMU}, False), {"雷达 IMU": ""})

    def test_valid_run_resets_after_gap_or_invalid_cloud(self):
        metric = Metric()
        for now, points, run in [(1, 8, 1), (1.1, 9, 2), (5, 6, 1), (5.1, 0, 0)]:
            metric.add(128, now)
            metric.sample(CLOUD, dict(valid_points=points))
            self.assertEqual(metric.report(now)["valid_run"], run)

    def test_bridge_preflight_reports_all_blockers_before_launching(self):
        with TemporaryDirectory() as tmp, patch("sensors.console.root", Path(tmp)), \
                patch("sensors.console.check_wifi_route", side_effect=RuntimeError("无路由")), \
                patch("sensors.console.socket.socket") as sock, patch("sensors.console.launch") as launch:
            sock.return_value.__enter__.return_value.connect_ex.return_value = 1
            opts = dict(managed=["--trace", str(Path(tmp) / "absent")])
            center = Center(dict(bridge=opts, wifi={"ip": "192.168.1.89"}, rtc={"robot": "192.168.1.96"}))
            center.start("bridge")
            center.thread.join(2)
            state = center.snapshot()
            self.assertEqual(state["status"], "offline")
            self.assertEqual(sum(bool(v) for v in state["checks"].values()), 3)
            self.assertIn("连接详情", state["error"])
            launch.assert_not_called()

    def test_tunnel_is_loopback_only_and_requires_ssh_confirmation(self):
        from io import BytesIO
        from threading import Event
        from sensors.console import onboard_tunnel
        with patch("sensors.console.interface_for"), patch("sensors.console.launch") as launch, \
                patch("sensors.console.stop_worker") as stop:
            child = launch.return_value
            child.stdout = BytesIO(b"AS2_FORWARD_READY\n")
            proc, endpoint = onboard_tunnel("192.168.123.47", Event())
            self.assertIs(proc, child)
            args = launch.call_args.args[0]
            self.assertIn("StrictHostKeyChecking=yes", args)
            self.assertIn("BatchMode=yes", args)
            self.assertEqual(args[-2], "as2-edu")
            self.assertEqual(args[args.index("-L")+1], endpoint[4:] + ":127.0.0.1:7447")
            stop.assert_not_called()
            child.stdout = BytesIO(b"")
            with self.assertRaisesRegex(RuntimeError, "SSH"):
                onboard_tunnel("192.168.123.47", Event())
            stop.assert_called_once_with(child, timeout=1)

    def test_onboard_never_starts_local_relay_or_accepts_endpoint_from_browser(self):
        center = Center({"onboard": dict(ip="192.168.123.47", namespace="as2", kind="dds")})
        with patch("sensors.console.onboard_tunnel", return_value=(object(), "tcp/127.0.0.1:55555")), \
                patch("sensors.console.BridgeSource", side_effect=RuntimeError("test error")) as source, \
                patch("sensors.console.stop_worker") as stop, patch.object(center, "_launch_bridge") as local:
            center.action("start", {"source":"onboard", "endpoint":"tcp/other:7447"})
            center.thread.join(2)
            source.assert_called_once_with("tcp/127.0.0.1:55555", "as2", "dds")
            local.assert_not_called()
            stop.assert_called_once()
            self.assertEqual(center.snapshot()["error"], "test error")

    def test_bridge_lowstate_requires_a_live_wireless_source(self):
        center = Center({"wifi": {"ip": "192.168.1.89"}, "rtc": {"robot": "192.168.1.96"}})
        row = dict(topic="rt/lf/lowstate", selected=True, fresh=True, age_ms=12, frames=91,
                   sample=dict(tick=54, imu_state=dict(rpy=[0]*3, quaternion=[1,0,0,0]),
                               motor_state=[{"q": .25}]*35, wireless_remote=[42]))
        state = dict(source="bridge", status="live", ip="192.168.1.89", rows=[row],
                     updated=time.perf_counter(), wireless_relay=True, upstream=["192.168.123.161"])
        center.state = state
        low = center.bridge_lowstate()
        self.assertEqual(low["angles"], [.25]*12)
        self.assertEqual(low["frames"], 91)
        self.assertNotIn("wireless_remote", low)
        for changes in (dict(source="wired"), dict(source="rtc"), dict(wireless_relay=False),
                        dict(upstream=[]), dict(updated=state["updated"]-3), dict(status="offline"),
                        dict(rows=[dict(row, fresh=False)]), dict(rows=[dict(row, selected=False)])):
            center.state = dict(state, **changes)
            self.assertEqual(center.bridge_lowstate(), {})

    def test_local_registration_and_wrong_map(self):
        from sensors.local_map import build
        cloud = np.random.default_rng(1).uniform(-1, 1, (1200, 3))
        model, poses = build([(1, cloud), (2, cloud), (3, cloud - [.02, 0, 0])], 2)
        self.assertGreater(len(model), 100)
        self.assertEqual(poses[-1]["stage"], "localize")
        self.assertAlmostEqual(poses[-1]["map_T_sensor"][0][3], .02, places=3)
        frozen, localized = build([(4, cloud - [.01, 0, 0])], 0, model)
        np.testing.assert_array_equal(frozen, model)
        self.assertAlmostEqual(localized[0]["map_T_sensor"][0][3], .01, places=3)
        with self.assertRaisesRegex(ValueError, "overlap"):
            build([(1, cloud), (2, cloud), (3, cloud + 10)], 2)

    def test_trim_rejects_interior_holes(self):
        from sensors.lio import aligned_window
        frames = [dict(index=i, imu_covered=i != 2) for i in (1, 2, 3)]
        with self.assertRaisesRegex(ValueError, "coverage"):
            aligned_window({"cloud": {"frames": frames}})
        frames[1]["imu_covered"] = True
        with self.assertRaisesRegex(ValueError, "device_gap"):
            aligned_window({"cloud": {"frames": frames}, "issues": [{"reasons": ["device_gap"]}]})

    def test_lio_cdr_export_and_incomplete_rejection(self):
        import struct
        from sensors.lio import PAIR, CLOUD_TOPIC, IMU_TOPIC, prepare, scan_layout
        T = ROS.types
        xyz = T["geometry_msgs/msg/Vector3"](0., 0., 0.)
        quat = T["geometry_msgs/msg/Quaternion"](0., 0., 0., 1.)
        field = T["sensor_msgs/msg/PointField"]
        fields = [field(n, i*4, 7, 1) for i, n in enumerate(("x", "y", "z", "intensity"))]
        fields += [field("ring", 16, 4, 1), field("timestamp", 18, 8, 1)]
        with TemporaryDirectory() as tmp:
            for missing in (True, False):
                src = Path(tmp) / ("src" + str(missing))
                dst = Path(tmp) / "dst"
                inputs = []
                with Writer(src, version=8) as bag:
                    channels = {k: bag.add_connection(k, v[1], typestore=ROS) for k, v in PAIR.items()}
                    for ms in range(0, 61, 10):
                        h = T["std_msgs/msg/Header"](T["builtin_interfaces/msg/Time"](1, ms*10**6), "lidar")
                        imu = T[PAIR[IMU_TOPIC][1]](h, quat, np.zeros(9), xyz, np.zeros(9), xyz, np.zeros(9))
                        items = [] if missing and ms == 0 else [(IMU_TOPIC, imu)]
                        if ms in (0, 20, 40):
                            raw = b"".join(struct.pack("<ffffHd", 1, 2, 3, 1, 127, 1+t*.001)
                                           for t in (ms, ms+15))
                            cloud = T[PAIR[CLOUD_TOPIC][1]](h, 1, 2, fields, False, 26, 52,
                                                            np.frombuffer(raw, dtype=np.uint8), True)
                            items.append((CLOUD_TOPIC, cloud))
                        for topic, msg in items:
                            data = ROS.serialize_cdr(msg, PAIR[topic][1])
                            inputs.append((PAIR[topic][0], 10**9+ms*10**6, bytes(data)))
                            delay = 30 if topic == IMU_TOPIC else 0
                            bag.write(channels[topic], 5*10**9+(ms+delay)*10**6, data)
                if missing:
                    with self.assertRaisesRegex(ValueError, "incomplete"):
                        prepare(src, dst)
                    self.assertFalse(dst.exists())
                    trimmed = Path(tmp) / "trimmed"
                    result = prepare(src, trimmed, trim_edges=True)
                    self.assertEqual(result["window"]["dropped"], 1)
                    with Reader(trimmed) as bag:
                        retained = [(c.topic, t, bytes(r)) for c, t, r in bag.messages()]
                        self.assertEqual(retained, inputs[1:])
                else:
                    self.assertEqual(prepare(src, dst)["max_ring"], 127)
                    with Reader(dst) as bag:
                        self.assertCountEqual([(c.topic, t, bytes(r)) for c, t, r in bag.messages()], inputs)
                    fields[4].offset = 12
                    with self.assertRaisesRegex(ValueError, "overlapping"):
                        scan_layout(cloud)

    def test_segments_keep_boundaries_and_detect_corruption(self):
        from sensors.segments import split, verify
        with TemporaryDirectory() as tmp:
            src = Path(tmp) / "src"
            dst = Path(tmp) / "parts"
            with Writer(src, version=8) as w:
                typename = "std_msgs/msg/String"
                channel = w.add_connection("/fixture", typename, typestore=ROS)
                for i, stamp in enumerate([100, 110, 110, 120]):
                    w.write(channel, stamp, ROS.serialize_cdr(ROS.types[typename](str(i)), typename))
            summary = split(src, dst, 1024, 10)
            self.assertEqual(summary["segments"], 3)
            self.assertEqual(summary, verify(dst))
            with self.assertRaises(FileExistsError):
                split(src, dst, 1024, 10)
            with self.assertRaises(ValueError):
                split(src, src / "nested", 1024, 10)
            with patch("sensors.segments.shutil.disk_usage", return_value=SimpleNamespace(free=RESERVE)):
                with self.assertRaisesRegex(ValueError, "insufficient space"):
                    split(src, Path(tmp) / "low", 1024, 10)
            m = json.loads((dst / "manifest.json").read_text())
            m["parts"][1]["sha256"] = "bad"
            with self.assertRaisesRegex(ValueError, "segment mismatch"):
                verify(dst, m)

    def test_local_replay_rejects_paths(self):
        for name in ("", "..", "../as2-20261212T140421-856784Z", "as2-local.db3"):
            for read in (recording, preview_cloud):
                with self.subTest(name=name, reader=read.__name__), self.assertRaises(ValueError):
                    read(name)

    def test_library_preview_reads_only_first_cloud(self):
        import sqlite3
        from contextlib import closing
        from sensors.schema import ros_name

        name = "as2-20261212T140421-856784Z"
        with TemporaryDirectory() as tmp, patch("sensors.replay.DATA", Path(tmp)):
            folder = Path(tmp) / name
            folder.mkdir()
            path = folder / (name + ".db3")
            with closing(sqlite3.connect(path)) as db:
                db.execute("CREATE TABLE topics(id, name, type, serialization_format)")
                db.execute("CREATE TABLE messages(id, topic_id, timestamp, data)")
                db.execute("INSERT INTO topics VALUES(1, ?, ?, 'cdr')", (CLOUD[2:], ros_name(ROBOT[CLOUD])))
                db.commit()
                with self.assertRaises(ValueError):
                    preview_cloud(name)
                (folder / "metadata.yaml").touch()
                self.assertEqual(preview_cloud(name), b"")
                db.executemany("INSERT INTO messages VALUES(?, 1, ?, ?)", [(1, 20, b"last"), (2, 10, b"first")])
                db.commit()
            before = list(folder.iterdir())
            with patch("sensors.replay.decode") as decode, patch("sensors.replay.cloud_values") as points:
                points.return_value.tobytes.return_value = b"xyz"
                self.assertEqual(preview_cloud(name), b"xyz")
                decode.assert_called_once_with(ROBOT[CLOUD], b"first")
                points.assert_called_once_with(decode.return_value, 8000)
            self.assertCountEqual(before, folder.iterdir())
            from sensors.replay import _indexed
            with patch("sensors.replay.decode") as decode, patch("sensors.replay.preview",return_value=({}, "xyz")):
                meta, scans = _indexed(path, 0)
                decode.assert_not_called()
                self.assertEqual(len(scans), 2)
                self.assertTrue(meta["indexed"])
                self.assertEqual(scans[1], "xyz")
                decode.assert_called_once_with(ROBOT[CLOUD], b"last")

    def test_split_orin_bag(self):
        import sqlite3
        from contextlib import closing
        from sensors.bags import catalog
        from sensors.schema import ros_name
        name = "record-123456789abc"
        with TemporaryDirectory() as tmp, patch("sensors.replay.DATA", Path(tmp)):
            folder = Path(tmp)/name
            folder.mkdir()
            (folder/"metadata.yaml").write_text(
                "rosbag2_bagfile_information:\n    duration: {nanoseconds: 1000000}\n"
                "    message_count: 2\n    relative_file_paths: [x_2.db3, x_10.db3]\n")
            for i in (2, 10):
                with closing(sqlite3.connect(folder/f"x_{i}.db3")) as db:
                    db.execute("CREATE TABLE topics(id, name, type, serialization_format)")
                    db.execute("CREATE TABLE messages(id, topic_id, timestamp, data)")
                    db.execute("INSERT INTO topics VALUES(?, ?, ?, 'cdr')", (i, CLOUD[2:], ros_name(ROBOT[CLOUD])))
                    db.execute("INSERT INTO messages VALUES(1, ?, ?, ?)", (i, i, bytes([i])))
                    db.commit()
            self.assertEqual(catalog(Path(tmp), None)[0]["count"], 2)
            with patch("sensors.replay.decode", side_effect=lambda _, raw:raw), \
                 patch("sensors.replay.preview", side_effect=lambda _, raw:({},raw)):
                meta, scans = recording(name)
                self.assertEqual(meta["name"], name)
                self.assertEqual([scans[0], scans[1]], [bytes([2]), bytes([10])])
            (folder/"x_10.db3").unlink()
            with self.assertRaises(ValueError):
                recording(name)

    def test_local_replay_timeline(self):
        from sensors.collector import LASER_IMU

        for file in DATA.glob("as2-*/*.db3"):
            if file.stat().st_size > 64 * 1024**2 or not (file.parent / "metadata.yaml").exists():
                continue
            with Reader(file.parent) as bag:
                stamps = [stamp for c, stamp, raw in bag.messages()
                          if "rt" + c.topic in (LASER_IMU, CLOUD)]
            if not 0 < len(stamps) <= 20000:
                continue
            meta, clouds = recording(file.parent.name)
            json.dumps(meta, allow_nan=False)
            streams = {s["topic"]: s["events"] for s in meta["streams"]}
            timeline = sorted(e[0] for events in streams.values() for e in events)
            self.assertEqual(timeline, [(stamp - stamps[0]) / 1e6 for stamp in sorted(stamps)])
            self.assertEqual(meta["duration"], timeline[-1])
            self.assertEqual([len(c) for c in clouds],
                             [e[2]["valid_points"] for e in streams.get(CLOUD, [])])
            return
        self.skipTest("No completed local LiDAR recording")

    def test_isolation(self):
        self.assertIn("127.0.0.1", LOCAL_XML)
        self.assertNotIn("192.168.", LOCAL_XML)
        self.assertNotEqual(LOCAL_DOMAIN, 0)
        self.assertTrue(NORMAL <= SENSORS <= set(ROBOT))
        for kind in ["dds", "ros2dds"]:
            cfg = json.loads((ROOT / f"deploy/zenoh/{kind}.json5").read_text(encoding="utf-8-sig"))
            self.assertEqual(cfg["listen"]["endpoints"], ["tcp/127.0.0.1:7447"])
            self.assertEqual(cfg["plugins"][kind]["domain"], LOCAL_DOMAIN)
            acl = cfg["access_control"]
            self.assertTrue(acl["enabled"])
            self.assertEqual(acl["default_permission"], "deny")
            expected = {"as2/" + (local_topic(t) if kind == "dds" else t[3:]) for t in SENSORS}
            for rule in acl["rules"]:
                self.assertEqual(set(rule["key_exprs"]), expected)
                self.assertIn(
                    (rule["flows"][0], rule["messages"][0]),
                    [("ingress", "declare_subscriber"), ("egress", "put")],
                )
            if kind == "dds":
                allow = cfg["plugins"][kind]["allow"][0]
                for k in expected:
                    self.assertTrue(re.fullmatch(allow, k))
                for k in [
                    "as2/rt/lowcmd",
                    "as2/rt/api/sport/request",
                    "as2/rt/arm_sdk",
                    "as2/rt/lowstate/extra",
                ]:
                    self.assertFalse(re.search(allow, k))
            else:
                self.assertFalse(cfg["plugins"][kind]["allow"]["subscribers"])
        self.assertFalse(any("cmd" in k or "/api/" in k for k in ROBOT))

    def test_safe_interface(self):
        for peers in ([], ["1.1.1.1"]):
            with self.subTest(peers=peers), self.assertRaises(ValueError):
                config("127.0.0.1", "peer", peers)
        self.assertEqual(
            locators("udp/192.168.123.161:41235@3 udp/192.168.123.22:555@3"), ["192.168.123.161:41235"]
        )
        with self.assertRaises(ValueError):
            BridgeSource("tcp/127.0.0.1:7447", "**")

    def test_no_stale(self):
        m = Metric()
        for i in range(50):
            m.add(60, i / 10)
            m.sample("rt/imu", {"stamp": i / 10 + 1})
        self.assertAlmostEqual(m.report(5)["p99_ms"], 100)
        self.assertIn("sample", m.report(5))
        self.assertNotIn("sample", m.report(7))
        self.assertNotIn("sample", m.report(5, False))
        m.add(60, 7)
        m.sample("rt/imu", {"stamp": 6})
        self.assertFalse(m.report(7)["fresh"])
        m.add(60, 7.1)
        m.sample("rt/imu", {"stamp": 5})
        self.assertEqual(m.backwards, 1)
        self.assertIsNone(m.report(7.1)["latency_ms"])
        self.assertFalse(validity("webrtc/video", dict(width=1280, height=720)))

    def test_cdr_roundtrip(self):
        raw = bytes(range(256))
        for t in ("rt/lf/sportmodestate", "rt/sportmodestate", CLOUD):
            self.assertEqual(unpack(t, pack(t, raw)), raw)
        self.assertIn("rt/lf/lowstate", RECORDABLE)
        self.assertNotIn("rt/lowcmd", RECORDABLE)
        self.assertIn(CLOUD, RECORDABLE)
        self.assertEqual(capacity(RESERVE), 0)
        self.assertLessEqual(capacity(RESERVE * 9), RESERVE)

    def test_guards(self):
        server = Center({})
        for op, data in [
            ("start", {"source": "bridge"}),
            ("select", {"topic": "rt/lowcmd", "enabled": True}),
            ("record", {}),
        ]:
            with self.assertRaises(ValueError):
                server.action(op, data)
        self.assertEqual(server.snapshot()["rows"], [])

    def test_type_support(self):
        for k in ["rt/tf", "rt/scan", "rt/joint_states", "rt/imu", "rt/odom"]:
            ROBOT[k].__idl__.populate()

    def test_saved_robot_samples(self):
        path = ROOT / ".cache/sensors/wifi-5min.json"
        if not path.exists():
            self.skipTest("No local AS2 capture")
        metrics = json.loads(path.read_text(encoding="utf8"))["metrics"]
        names = set()
        for k in ("rt/lf/lowstate", "rt/lf/bmsstate"):
            for obj in standard_messages(k, metrics[k]["sample"]):
                names.add(obj.__msgtype__)
                raw = ROS.serialize_cdr(obj, obj.__msgtype__)
                restored = ROS.deserialize_cdr(raw, obj.__msgtype__)
                self.assertEqual(restored.header.stamp.sec, 0)
                self.assertEqual(restored.header.frame_id, "")
        self.assertEqual(
            names, {"sensor_msgs/msg/JointState", "sensor_msgs/msg/Imu", "sensor_msgs/msg/BatteryState"}
        )
