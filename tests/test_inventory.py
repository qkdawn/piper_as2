import ast
import contextlib
import io
from pathlib import Path
import runpy
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "script"
inventory = runpy.run_path(str(SCRIPT / "jetson-preflight.py"))["inventory"]


class InventoryTests(unittest.TestCase):
    def test_incomplete_release(self):
        files = {"/etc/os-release": 'PRETTY_NAME="Ubuntu Example"',
                 "/proc/device-tree/model": "Test carrier"}
        calls = []

        def run(*args):
            calls.append(args)
            return "35.fixture" if args[-1] == "nvidia-l4t-core" else None
        report = inventory("/fixture", files.get, run, lambda _: NS(free=200), lambda: "test")
        self.assertEqual(report["os"], "Ubuntu Example")
        self.assertEqual(report["free_bytes"], 200)
        self.assertEqual(report["packages"]["nvidia-l4t-core"], "35.fixture")
        self.assertIsNone(report["packages"]["nvidia-jetpack"])
        self.assertFalse(report["recovery_verified"])
        self.assertLessEqual({args[0] for args in calls}, {"findmnt", "timedatectl", "dpkg-query"})

    def test_missing_storage(self):
        def missing(_):
            raise PermissionError
        result = inventory("/", lambda _: None, lambda *_: None, missing, lambda: "test")
        self.assertIsNone(result["free_bytes"])
        self.assertIsNone(result["os"])

    def test_existing_discovery_observer_with_in_memory_ros(self):
        # Never execute the surrounding device-specific shell or import real rclpy.
        text = (SCRIPT / "inspect-as2-ros.sh").read_text(encoding="utf8")
        body = text.split("<<'PY'", 1)[1].split("\n", 1)[1].split("\nPY\n", 1)[0]
        syntax = ast.parse(body)
        calls = {n.func.attr for n in ast.walk(syntax)
                 if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
        self.assertFalse(calls & {"create_publisher", "create_client", "create_subscription", "publish"})
        events = []
        node = NS(get_node_names_and_namespaces=lambda: [("fixture", "/")],
                  get_topic_names_and_types=lambda: [("/test", ["example/msg/Example"])],
                  get_publishers_info_by_topic=lambda _: [NS(node_namespace="/", node_name="fixture")],
                  destroy_node=lambda: events.append("destroy"))

        def create(name, **kwargs):
            self.assertFalse(kwargs["enable_rosout"])
            self.assertFalse(kwargs["start_parameter_services"])
            return node
        fake = NS(init=lambda: events.append("init"), create_node=create,
                  shutdown=lambda: events.append("shutdown"))
        output = io.StringIO()
        with patch.dict("sys.modules", {"rclpy": fake}), patch("time.sleep"), contextlib.redirect_stdout(output):
            exec(compile(syntax, "fixture", "exec"), {})
        self.assertEqual(events, ["init", "destroy", "shutdown"])
        self.assertIn('TOPIC ["/test", ["example/msg/Example"], ["/fixture"]]', output.getvalue())
        parse = runpy.run_path(str(SCRIPT / "as2-inventory.py"))["graph"]
        self.assertEqual(list(parse(output.getvalue())), [["/test", ["example/msg/Example"], ["/fixture"]]])
