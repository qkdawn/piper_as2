import ast
import contextlib
import io
from pathlib import Path
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "script"


class InventoryTests(unittest.TestCase):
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
