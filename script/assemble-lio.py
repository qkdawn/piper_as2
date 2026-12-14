"""Export the native FAST-LIO map and its trajectory to the offline viewer."""
import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
from sensors.local_map import encode_map
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "onboard"))
from pcd import xyz as read_xyz


def assemble(source, output, up=None):
    data = json.loads((source/'poses.json').read_text())
    poses = []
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
        if poses and stamp <= poses[-1]['stamp_ns']:
            raise ValueError("unordered poses")
        pose = np.eye(4)
        pose[:3, :3] = basis @ Rotation.from_quat(quat).as_matrix()
        pose[:3, 3] = basis @ [x,y,z]
        if not np.isfinite(pose).all():
            raise ValueError("invalid pose")
        poses.append(dict(stamp_ns=stamp,stage="map",map_T_sensor=pose.tolist(),
                          rmse_m=None,overlap=None))
    if not poses:
        raise ValueError('missing trajectory')
    model = read_xyz(source/'fastlio.pcd') @ basis.T
    xyz = np.asarray([p["map_T_sensor"] for p in poses])[:,:3,3]
    raw = encode_map(model)
    meta = dict(method="fast_lio",frame="level" if up is not None else "camera_init",
                basis_from_camera_init=basis.tolist(),child="body",calibrated=False,
                source_poses=len(data["poses"]), map_points=len(model),map_scans=data["scans"],localized=0,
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
    args = parser.parse_args()
    assemble(args.source,args.output,args.up)
