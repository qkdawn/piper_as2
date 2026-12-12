"""Two independent Chrome contexts on a disposable offline dashboard."""
from pathlib import Path
import sys
import subprocess
import tempfile
import threading

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "web"))
from dashboard import make_server


def test():
    with tempfile.TemporaryDirectory() as tmp, make_server(
            0, offline=True, scene_file=Path(tmp)/"test.json") as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            if "--simulation" in sys.argv:
                subprocess.run(["node", "tests/browser-simulation.cjs", str(server.server_port)],
                               cwd=root, check=True, timeout=90)
            flags = ["--nav2"] if "--nav2" in sys.argv else []
            subprocess.run(["node", "tests/browser-lab.cjs", str(server.server_port), *flags], cwd=root,
                           check=True, timeout=360 if flags else 90)
        finally:
            server.shutdown()
            server.control.close()
            server.session.close()


if __name__ == "__main__":
    test()
