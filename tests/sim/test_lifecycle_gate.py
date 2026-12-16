"""Service discovery must fail closed before any navigation startup."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"ros2_ws/src/as2_localization"))
from as2_localization.runtime import wait_for_lifecycle


class LifecycleGate(unittest.TestCase):
    def test_ready_exit_and_timeout(self):
        srv = Mock()
        for state in ("ready", "dead", "timeout", "died_during_discovery"):
            with self.subTest(state=state), patch.dict(sys.modules, {"lifecycle_msgs.srv": srv}):
                node, child = Mock(), Mock()
                client = node.create_client.return_value
                child.poll.side_effect = [1] if state == "dead" else [None, 1 if state == "died_during_discovery" else None]
                client.wait_for_service.return_value = True
                with patch("as2_localization.runtime.time.monotonic", side_effect=[0., 6. if state == "timeout" else .1]):
                    if state == "ready":
                        wait_for_lifecycle(node, child, "map_server")
                    else:
                        with self.assertRaisesRegex(RuntimeError, "map_server"):
                            wait_for_lifecycle(node, child, "map_server")
                node.create_client.assert_called_once_with(srv.GetState, "/map_server/get_state")
                node.destroy_client.assert_called_once_with(client)
                if state in ("dead", "timeout"):
                    client.wait_for_service.assert_not_called()
