"""Evaluate withheld scans near the last FAST-LIO pose, without modifying the map."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
from rosbags.rosbag2 import Reader
from scipy.spatial import cKDTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
from sensors.lio import CLOUD_TOPIC, messages
from sensors.cloud import cloud_xyz
from sensors.local_map import register, voxel


def evaluate(folder, base, output, after_ns, iterations):
    meta = json.loads((base/'trajectory.json').read_text())
    if meta['method'] != 'fast_lio' or after_ns <= meta['poses'][-1]['stamp_ns']:
        raise ValueError('need scans held out after mapping')
    raw_map = (base/'map.ply').read_bytes()
    if hashlib.sha256(raw_map).hexdigest() != meta['map_sha256']:
        raise ValueError('reference map checksum mismatch')
    ref = np.frombuffer(raw_map.split(b'end_header\n',1)[1],dtype='<f4').reshape(-1,3)
    tree = cKDTree(ref)
    seed = np.array(meta['poses'][-1]['map_T_sensor'])
    results = []
    with Reader(folder) as reader, output.open('x',newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['device_ns','status','x_m','y_m','z_m','rmse_m','overlap'])
        for topic, _, _, msg in messages(reader):
            if topic != CLOUD_TOPIC:
                continue
            stamp = msg.header.stamp.sec*10**9+msg.header.stamp.nanosec
            if stamp < after_ns:
                continue
            points = cloud_xyz(msg,12000)
            points = voxel(points[np.linalg.norm(points,axis=1)>.5],.06)
            try:
                pose, error, fraction = register(points,tree,seed,iterations=iterations)
            except ValueError as exc:
                writer.writerow([stamp,str(exc),'','','','',''])
                continue
            values = [*pose[:3,3],error,fraction]
            writer.writerow([stamp,'ok',*values])
            results.append(values)
    if not results:
        raise ValueError('no accepted localizations')
    x = np.array(results)
    print(json.dumps(dict(accepted=len(x), range_xyz_m=np.ptp(x[:,:3],axis=0).tolist(),
                          median_rmse_m=float(np.median(x[:,3])), min_overlap=float(x[:,4].min()))))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    parser.add_argument('base',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--after-ns',type=int,required=True)
    parser.add_argument('--iterations',type=int,choices=(45,90),default=90)
    args = parser.parse_args()
    evaluate(args.folder,args.base,args.output,args.after_ns,args.iterations)
