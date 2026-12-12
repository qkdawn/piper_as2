"""Launch a private loopback dashboard and compare identical HTTP probes with/without a viewer."""
from http.client import HTTPConnection
from pathlib import Path
import json
import statistics
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]


def serve():
    sys.path.insert(0, str(ROOT / 'web'))
    from dashboard import make_server
    with make_server(0, offline=True) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        print(server.server_port, flush=True)
        try:
            sys.stdin.read()
        finally:
            server.shutdown()
            server.control.close()
            server.session.close()


def measure(port, viewer):
    import psutil
    origin = f'http://127.0.0.1:{port}'

    def query(op=None):
        conn = HTTPConnection('127.0.0.1', port, timeout=25)
        try:
            body = json.dumps(dict(op=op, instance=instance)) if op else None
            conn.request('POST' if op else 'GET', '/api/simulation', body,
                         {'Origin': origin, 'Content-Type': 'application/json'})
            res = conn.getresponse()
            data = json.loads(res.read())
            if res.status != 200:
                raise RuntimeError(data)
            return data
        finally:
            conn.close()

    instance = None
    instance = query('start')['instance']
    browser = None
    try:
        if viewer:
            browser = launch(['node', 'tests/browser-simulation.cjs', str(port), '--bench'])
            if browser.stdout.readline().strip() != 'READY':
                raise RuntimeError('Viewer not ready')
        query('resume')
        time.sleep(1)
        processes = psutil.Process().children(recursive=True)
        for proc in processes:
            proc.cpu_percent()
        start = time.perf_counter()
        first = query()['time']
        observations = []
        while time.perf_counter() - start < 5:
            tick = time.perf_counter()
            state = query()
            observations.append(1000 * (time.perf_counter() - tick))
            time.sleep(max(0, tick + .05 - time.perf_counter()))
        rtf = (query()['time'] - first) / (time.perf_counter() - start)
        cpu = rss = 0
        for proc in processes:
            try:
                cpu += proc.cpu_percent()
                rss += proc.memory_info().rss
            except psutil.NoSuchProcess:
                pass
        if browser and browser.poll() is not None:
            raise RuntimeError('Viewer closed')
        print(dict(viewer=viewer, probes=len(observations), rtf=round(rtf, 3),
                   cpu_pct_one_core=round(cpu, 1), rss_MiB=round(rss/2**20),
                   median_ms=round(statistics.median(observations), 2),
                   p95_ms=round(statistics.quantiles(observations, n=20)[18], 2)))
        query('stop')
    finally:
        if browser:
            finish(browser)


def launch(args):
    return subprocess.Popen(args, cwd=ROOT, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE)


def finish(child):
    child.communicate(timeout=25)
    if child.returncode:
        raise subprocess.CalledProcessError(child.returncode, child.args)


if __name__ == '__main__':
    if '--serve' in sys.argv:
        serve()
    else:
        dashboard = launch([str(ROOT / '.venv-webrtc/Scripts/python.exe'), '-B', '-X', 'utf8',
                            str(Path(__file__).resolve()), '--serve'])
        try:
            port = int(dashboard.stdout.readline())
            for mode in (False, True):
                measure(port, mode)
        finally:
            finish(dashboard)
