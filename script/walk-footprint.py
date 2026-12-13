"""Recompute the nominal footprint from the pinned local MuJoCo meshes."""
from pathlib import Path
import sys
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
from simulation.physics import Drop, REV, mj


def bounds():
    scene = Drop()
    model, data = scene.model, scene.data
    points = []
    for i in range(model.ngeom):
        if model.geom_bodyid[i] and model.geom_type[i] == mj.mjtGeom.mjGEOM_MESH:
            j = model.geom_dataid[i]
            start = model.mesh_vertadr[j]
            vertices = model.mesh_vert[start:start + model.mesh_vertnum[j]]
            world = vertices @ data.geom_xmat[i].reshape(3, 3).T + data.geom_xpos[i]
            points.append(world[:, :2] - data.qpos[:2])
    xy = np.vstack(points)
    return xy.min(axis=0), xy.max(axis=0)


if __name__ == "__main__":
    lo, hi = bounds()
    print(REV, lo, hi)
    print("front, rear, half width (mm)", np.ceil(1000*np.array([hi[0], -lo[0], max(-lo[1], hi[1])])))
