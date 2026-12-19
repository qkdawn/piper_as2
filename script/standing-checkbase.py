"""Generate per-unit static CheckBase overrides for deploy-navigation.py --inputs."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import yaml
from scipy.ndimage import binary_dilation


def calibration(clouds):
    # This AS2 has identity LiDAR -> FAST-LIO body extrinsics. Never learn from
    # a single pose, or a stationary nearby obstacle could become a blind spot.
    ball = np.sum((np.indices((7, 7, 7)) - 3)**2, axis=0) <= 9
    fixed = np.ones((173, 173, 173), dtype=bool)
    seen = set()
    for points in clouds:
        near = points[np.linalg.norm(points, axis=1) < .165]
        cells = np.zeros_like(fixed)
        cells[tuple((np.rint(near * 500).astype(int) + 86).T)] = True
        seen.add(hashlib.sha256(cells).digest())
        fixed &= binary_dilation(cells, structure=ball)
    if len(seen) < 4 or not fixed.any():
        raise ValueError('Need four distinct JT128 reference segments with recurring echoes')
    return fixed


def prepare(reference, output, inputs):
    root = Path(__file__).resolve().parents[1] / 'onboard'
    files = json.loads(inputs.read_text(encoding='utf8')) if inputs else {}
    files['nav_perception.py'] = str(root / 'nav_perception.py')
    with np.load(reference, allow_pickle=False) as data:
        mask = calibration(data[key] for key in data.files)
    output.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(output / 'fixed_echoes.npz', mask=mask)
    config = yaml.safe_load((root / 'navigation.yaml').read_bytes())
    monitor = config['collision_monitor']['ros__parameters']
    # Measured standing pose, rounded out to mm. No gait or braking margin.
    monitor['CheckBase']['points'] = json.dumps([
        [.340, .233], [-.405, .233], [-.405, -.226], [.340, -.226]])
    raw = yaml.safe_dump(config, sort_keys=False).encode()
    digest = hashlib.sha256(raw).hexdigest()
    (output / 'navigation.yaml').write_bytes(raw)
    (output / 'navigation.yaml.sha256').write_bytes((digest + '  navigation.yaml\n').encode())
    meta = json.loads((root / 'configuration.json').read_bytes())
    meta['navigation_sha256'] = digest
    meta['adapters'] = [s for s in meta['adapters'] if 'footprints inset' not in s]
    meta['adapters'].append('AS2 static CheckBase 745 x 459 mm, unchanged costmaps, JT128 fixed echo mask on scan only')
    meta['reference_sha256'] = hashlib.sha256(reference.read_bytes()).hexdigest()
    (output / 'configuration.json').write_bytes(json.dumps(meta, indent=2).encode())
    for name in ('navigation.yaml', 'navigation.yaml.sha256', 'configuration.json', 'fixed_echoes.npz'):
        files[name] = str((output / name).resolve())
    (output / 'inputs.json').write_text(json.dumps(files, indent=2), encoding='utf8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reference', type=Path, help='NPZ with one raw XYZ array in metres per independent scene')
    parser.add_argument('output', type=Path)
    parser.add_argument('--inputs', type=Path)
    args = parser.parse_args()
    prepare(args.reference, args.output, args.inputs)
