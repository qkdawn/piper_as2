"""Fuse FAST-LIO registered clouds in camera_init without applying body poses twice."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation


def assemble(source, output, up=None, until_ns=None):
    data = json.loads((source/'poses.json').read_text())
    frames = set(data['registered'])
    poses, cells = [], {}
    basis = np.eye(3)
    if up is not None:
        z = np.asarray(up, dtype=float)
        if not 8 < np.linalg.norm(z) < 12:
            raise ValueError("expected static specific force in m/s^2")
        z /= np.linalg.norm(z)
        y = np.cross(z, [1.,0.,0.])
        if np.linalg.norm(y) < .1:
            raise ValueError("X axis too close to vertical")
        y /= np.linalg.norm(y)
        basis = np.vstack([np.cross(y,z), y, z])
    for stamp, x, y, z, *quat in data['poses']:
        if until_ns is not None and stamp > until_ns:
            break
        if stamp not in frames:
            continue
        if poses and stamp <= poses[-1]['stamp_ns']:
            raise ValueError("unordered poses")
        pose = np.eye(4)
        pose[:3, :3] = basis @ Rotation.from_quat(quat).as_matrix()
        pose[:3, 3] = basis @ [x,y,z]
        if not np.isfinite(pose).all():
            raise ValueError("invalid pose")
        points = np.load(source/f'{int(stamp)}.npy', allow_pickle=False)
        if points.ndim != 2 or points.shape[1] != 3 or not np.isfinite(points).all():
            raise ValueError("invalid points")
        points = points @ basis.T
        points = points[np.linalg.norm(points-pose[:3,3],axis=1)<20]
        voxels = np.floor(points/.05).astype(np.int32)
        keys, ids = np.unique(voxels,axis=0,return_index=True)
        for key, p in zip(map(tuple,keys),points[ids]):
            if key not in cells:
                cells[key] = [p.copy(),1]
            else:
                cells[key][0] += p
                cells[key][1] += 1
        poses.append(dict(stamp_ns=stamp,stage="map",map_T_sensor=pose.tolist(),
                          rmse_m=None,overlap=None))
    if len(poses) < 10:
        raise ValueError("insufficient matched output")
    model = np.asarray([p/n for p,n in cells.values() if n>=2],dtype='<f4')
    if not len(model):
        raise ValueError("no repeated voxels")
    xyz = np.asarray([p["map_T_sensor"] for p in poses])[:,:3,3]
    header = ("ply\nformat binary_little_endian 1.0\nelement vertex %d\n"
              "property float x\nproperty float y\nproperty float z\nend_header\n") % len(model)
    raw = header.encode("ascii")+model.tobytes()
    meta = dict(method="fast_lio",frame="level" if up is not None else "camera_init",
                basis_from_camera_init=basis.tolist(),child="body",calibrated=False,
                until_ns=until_ns, source_poses=len(data["poses"]), map_points=len(model),map_scans=len(poses),localized=0,
                map_sha256=hashlib.sha256(raw).hexdigest(),
                max_distance_m=float(np.linalg.norm(xyz-xyz[0],axis=1).max()),
                end_distance_m=float(np.linalg.norm(xyz[-1]-xyz[0])),
                max_step_m=float(np.linalg.norm(np.diff(xyz,axis=0),axis=1).max()))
    output.mkdir()
    (output/'map.ply').write_bytes(raw)
    (output/'trajectory.json').write_text(json.dumps(dict(**meta,poses=poses),allow_nan=False))
    print(json.dumps(meta))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument('--up',nargs=3,type=float)
    parser.add_argument('--until-ns',type=int,help="last trusted device time, inclusive")
    args = parser.parse_args()
    assemble(args.source,args.output,args.up,args.until_ns)
