"""Optional independent Open3D global registration on check_registration samples.

The registrar reads only the two point clouds. It has no path to the simulation,
scores, previous pose or Locator. Use as an offline comparison only.
"""
import argparse
import json
import math
import os
from pathlib import Path
import time

os.environ.setdefault("OMP_NUM_THREADS","1")
import numpy as np
import open3d as o3d

reg = o3d.pipelines.registration


def features(full):
    cloud = full.voxel_down_sample(.12)
    cloud.estimate_normals(o3d.geometry.KDTreeSearchParamHybrid(radius=.3,max_nn=40))
    cloud.orient_normals_to_align_with_direction()
    f = reg.compute_fpfh_feature(cloud,o3d.geometry.KDTreeSearchParamHybrid(radius=.6,max_nn=100))
    return cloud,f


def register(target, observed):
    ref, fref = features(target)
    src, fsrc = features(observed)
    poses = []
    for seed in (103,205,307):
        o3d.utility.random.seed(seed)
        rough = reg.registration_ransac_based_on_feature_matching(
            src,ref,fsrc,fref,True,.18,reg.TransformationEstimationPointToPoint(False),3,
            [reg.CorrespondenceCheckerBasedOnEdgeLength(.9),
             reg.CorrespondenceCheckerBasedOnDistance(.18)],
            reg.RANSACConvergenceCriteria(100000,.999))
        if rough.fitness < .5 or rough.transformation[2,2] < .98:
            continue
        fine = reg.registration_icp(observed,target,.14,rough.transformation,
            reg.TransformationEstimationPointToPoint(),reg.ICPConvergenceCriteria(max_iteration=60))
        t = fine.transformation
        if (fine.fitness < .75 or fine.inlier_rmse > .075 or abs(t[2,3]) > .10 or
                t[2,2]<.998 or not np.isfinite(t).all()):
            continue
        poses.append([float(t[0,3]),float(t[1,3]),math.atan2(t[1,0],t[0,0])])
    if len(poses)<2:
        return None
    for p in poses[1:]:
        if math.dist(poses[0][:2],p[:2]) > .20 or abs(math.remainder(poses[0][2]-p[2],math.tau)) > .1:
            return None
    return poses[0]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset",type=Path)
    args = parser.parse_args()
    for case in sorted(args.dataset.glob("*/fastlio.pcd")):
        target = o3d.io.read_point_cloud(str(case))
        for raw in sorted(case.parent.glob("*.xyz")):
            source = o3d.geometry.PointCloud(o3d.utility.Vector3dVector(
                np.fromfile(raw,"<f4").reshape(-1,3).astype(float)))
            begin = time.monotonic()
            pose = register(target,source)
            data = dict(pose=pose,seconds=time.monotonic()-begin)
            print(case.parent.name,raw.stem,data,flush=True)
            raw.with_suffix(".open3d.json").write_text(json.dumps(data))
