"""Windows browser -> production HTTP/String adapter -> isolated ROS simulator.

No robot connection. Uses the existing uSLAM string payload over a local pipe;
map-picker data is a browser fixture, navigation feedback/actions are real ROS.
"""
import argparse
from pathlib import Path
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT/'web')]
from navigation_live import NavigationSession
from tests.as2_fixture import isolated_dashboard, running


class PipeConnection:
    def __init__(self, worker):
        self.worker, self.listeners = worker, set()
        self.lock = threading.RLock()
    @property
    def is_connected(self): return self.worker.poll() is None
    def subscribe(self, topic, callback):
        with self.lock: self.listeners.add(callback)
        def unsubscribe():
            with self.lock: self.listeners.discard(callback)
        return unsubscribe
    def publish(self, topic, text):
        with self.lock:
            self.worker.stdin.write(text+'\n')
            self.worker.stdin.flush()
    def read(self):
        for line in self.worker.stdout:
            if line.startswith('AS2NAV '):
                with self.lock:
                    for callback in list(self.listeners): callback({'data':line.strip()})
            else:
                print(line.rstrip(), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--follower', required=True, help='experimental binary absolute WSL path')
    options = parser.parse_args()
    log_path = ROOT/'.cache/waypoint-browser-worker.log'
    log_path.parent.mkdir(exist_ok=True)
    with log_path.open('w', encoding='utf-8') as log:
        worker = subprocess.Popen(['wsl','-d','AS2-ROS2','--exec','bash',
            'ros2_ws/run-offline.sh','check-patrol','--waypoint-follower',options.follower,
            '--waypoint-browser-worker'], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=log, text=True, encoding='utf-8', errors='replace', bufsize=1)
        connection = PipeConnection(worker)
        client = NavigationSession(connection)
        reader = threading.Thread(target=connection.read, daemon=True)
        reader.start()
        try:
            deadline = time.monotonic()+100
            while not client.snapshot().get('available'):
                if worker.poll() is not None:
                    raise RuntimeError('ROS worker exited; see '+str(log_path))
                if time.monotonic() > deadline:
                    raise TimeoutError('ROS startup; see '+str(log_path))
                time.sleep(.05)
            app = isolated_dashboard()
            with running(app):
                app.session.navigation_action = client.action
                subprocess.run(['node','tests/browser-live-navigation.cjs',str(app.server_port),'--ros'],
                               cwd=ROOT, check=True, timeout=130)
            snapshot = client.snapshot()
            assert snapshot['phase'] == 'arrived' and snapshot['completed'] == 2, snapshot
            print('Verified production HTTP/String bridge with real ROS simulation; completed=2', flush=True)
        finally:
            client.close()
            worker.stdin.close()
            worker.wait(timeout=45)
            reader.join(timeout=5)
        if worker.returncode:
            raise RuntimeError('ROS worker exit '+str(worker.returncode)+'; see '+str(log_path))


if __name__ == '__main__': main()
