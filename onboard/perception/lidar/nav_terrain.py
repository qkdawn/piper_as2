"""AS2 5 cm body voxels -> leveled, ternary Nav2 terrain snapshot."""
from collections import deque
import subprocess
from threading import Thread

import numpy as np


def level_rotation(pose):
    r = pose[:3, :3]
    a = np.arctan2(r[1, 0], r[0, 0])
    c, s = np.cos(a), np.sin(a)
    return np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]]) @ r


def clearance(model, frames, base):
    # Support along gravity for the articulated URDF, retaining the existing
    # 62 cm navigation envelope even when the robot crouches.
    top = .62
    for link, offset, kind, size in model.shapes:
        t = base @ frames[link] @ offset
        z = t[2, :3]
        if kind == 'sphere':
            radius = size
        elif kind == 'box':
            radius = np.abs(z) @ size
        else:
            radius = np.hypot(*z[:2])*size[0] + abs(z[2])*size[1]
        top = max(top, t[2, 3] + radius)
    return top


def self_voxels(local, rotation, model, frames):
    # Model grids use 2 mm samples. A 5 cm occupied voxel can straddle a limb
    # even if its center is outside. Test its interior at center, faces, edges
    # and corners, preselecting only cells intersecting each link's bounds.
    half = .025
    samples = (np.indices((3, 3, 3)).reshape(3, -1).T - 1) * (half - model.pitch/2)
    own = np.zeros(len(local), bool)
    for name, (grid, start) in model.grids.items():
        link = frames[name]
        axes = rotation @ link[:3, :3]
        radius = half*np.abs(axes).sum(axis=0)
        # Cull in base_link axes before transforming the few possible matches.
        half_size = (np.array(grid.shape)-1)*(.5*model.pitch)
        middle = link[:3, 3] + link[:3, :3] @ (start + half_size)
        extent = np.abs(link[:3, :3]) @ (half_size + radius)
        valid = ~own
        for i in range(3):
            valid &= np.abs(local[:, i] - middle[i]) <= extent[i]
        idx = np.flatnonzero(valid)
        if not len(idx):
            continue
        center = (local[idx] - link[:3, 3]) @ link[:3, :3] - start
        points = center[:, None, :] + samples @ axes
        ijk = np.rint(points/model.pitch).astype(int)
        rows, cols = np.nonzero(((ijk >= 0) & (ijk < grid.shape)).all(axis=2))
        inside = grid[tuple(ijk[rows, cols].T)]
        own[idx[rows[inside]]] = True
    return own


def fuse(bits, volume, origin, pose):
    """Reindex odom voxel centers using the cloud's interpolated factory pose."""
    index = np.flatnonzero(volume)
    world = (np.column_stack((index & 127, (index >> 7) & 127, index >> 14)) + .5)*.05 + origin
    body = (world - pose[:3, 3]) @ pose[:3, :3]
    cells = np.floor((body + [3.2, 3.2, .60])/.05).astype(np.int32)
    x, y, z = cells.T
    valid = (x >= 0) & (x < 128) & (y >= 0) & (y < 128) & (z >= 0) & (z < 24)
    indices = cells[valid]
    # Retain the actual 3D center. Quantizing twice can lift a floor return
    # into a collision layer. Keep collision cells without a voxel counterpart.
    extra = bits.copy()
    extra[tuple(indices.T[::-1])] = 0
    return extra, body[valid], indices


def verify_volume(surface, layers, volume, origin, raw, mount, model, q):
    extra, points, indices = fuse(layers, volume, origin, raw)
    grid, stats = project(surface, extra, level_rotation(raw), mount, model, q,
                          (points, indices, raw[:3, :3]))
    stats.update(collision=int(layers.sum()), volume=int(volume.sum()),
                 collisionOnly=int(extra.sum()), volumeInGrid=len(points))
    return grid, stats


def project(surface, bits, tilt, mount, model, joints, voxels=None):
    frames = model.poses(joints)
    sensor = mount.copy()
    sensor[:3, :3] = tilt @ mount[:3, :3]
    base = sensor @ np.linalg.inv(model.mount)
    top = clearance(model, frames, base)
    index = np.flatnonzero(bits)
    x, y, z = index & 127, (index >> 7) & 127, index >> 14
    body = (np.column_stack((x, y, z)) + .5)*.05 - [3.2, 3.2, .60]
    split = len(body)
    if voxels is not None:
        points, indices, rotation = voxels
        body = np.vstack((body, points))
        x, y = np.concatenate((x, indices[:, 0])), np.concatenate((y, indices[:, 1]))
    xyz = body @ tilt.T
    xyz[:, 2] += mount[2, 3]
    local = (xyz - base[:3, 3]) @ base[:3, :3]
    near = np.flatnonzero(np.einsum('ij,ij->i', local, local) < 1.2**2)
    own = np.zeros(len(local), bool)
    axes = tilt.T @ base[:3, :3]
    idx = near[near < split]
    own[idx] = self_voxels(local[idx], axes, model, frames)
    if voxels is not None:
        idx = near[near >= split]
        own[idx] = self_voxels(local[idx], rotation @ axes, model, frames)

    # Both maps quantize surfaces. A voxel and the standing plane can
    # represent the same ground when their vertical intervals overlap.
    # Do not use the lowest neighbour (often below the actual floor).
    yy, xx = (np.indices(surface.shape) - 63.5)*.05
    h = xx*tilt[2, 0] + yy*tilt[2, 1] + surface*tilt[2, 2] + mount[2, 3]
    half = .025 * np.abs(tilt[2]).sum()
    depth = xyz[:, 2]
    ground = (~own & (np.abs(depth) <= half + .025))
    # HeightMap can resolve the surface within a collision voxel. Accept
    # it only if its own interval meets the plane and the voxel overlaps.
    refined = (~own & (np.abs(h[y, x]) <= .025 + 1e-7)
               & (np.abs(depth - h[y, x]) < half + .025 - 1e-7))
    support = np.full(surface.shape, -np.inf)
    np.maximum.at(support, (y[ground], x[ground]), depth[ground])
    # Legs may occlude a floor cell. Use the interval of adjacent
    # ground surfaces too, but never bridge across a missing layer.
    padded = np.pad(support, 1, constant_values=-np.inf)
    upper = np.maximum.reduce([padded[i:i+128, j:j+128] for i in range(3) for j in range(3)])
    level = upper[y, x]
    ground |= refined
    measured = np.isfinite(h[y, x])
    # An occupied layer touching the ground voxel has no resolved gap.
    # Preserve uncertainty, not a free ray. A separated layer, a taller
    # column, or a return without ground support still marks an obstacle.
    elevated = ~ground & (depth > 0) & (depth - half <= top)
    uncertain = elevated & measured & (depth - half <= level + half + .05*np.abs(tilt[2, :2]).sum() + 1e-9)
    hit = elevated & ~uncertain
    clear = ground & measured & (np.abs(depth - h[y, x]) <= half + .025)
    u, v = np.floor(xyz[:, :2].T/.05 + 64).astype(int)
    valid = ~own & (u >= 0) & (u < 128) & (v >= 0) & (v < 128)
    grid = np.full((128, 128), -1, np.int8)
    for select, value in ((clear, 0), (uncertain, -1), (hit, 100)):
        keep = valid & select
        grid[v[keep], u[keep]] = value
    return grid, dict(selfVoxels=int(own.sum()), clearance=float(top),
                      ambiguousVoxels=int((valid & uncertain).sum()),
                      validHeights=int(np.isfinite(surface).sum()), collision=int(bits.sum()),
                      lethal=int((grid == 100).sum()), free=int((grid == 0).sum()))


class Maps:
    def __init__(self, directory, *, verify_volume=False):
        self.verify_volume = verify_volume
        self.frames = 0
        self.latest = deque(maxlen=5)
        args = ['/bin/bash', str(directory/'navigation_frontend.sh'), 'maps']
        if verify_volume:
            args.append('--verify-volume')
        self.child = subprocess.Popen(args, stdout=subprocess.PIPE)
        self.thread = Thread(target=self.read, daemon=True)
        self.thread.start()

    def read(self):
        from nav_map_stream import HEADER, VERIFY_HEADER
        header = VERIFY_HEADER if self.verify_volume else HEADER
        size = header.size + 128*128*7 + (77824 if self.verify_volume else 0)
        while True:
            data = self.child.stdout.read(size)
            if len(data) != size:
                return
            ns, *origin = header.unpack_from(data)
            h = np.frombuffer(data, '<f4', 16384, header.size).reshape(128, 128)
            packed = np.frombuffer(data, np.uint8, offset=header.size+h.nbytes)
            layers = np.unpackbits(packed[:49152]).reshape(24, 128, 128)
            if self.verify_volume:
                volume = np.unpackbits(packed[49152:]).reshape(38, 128, 128)
                self.latest.append((ns, h, layers, volume, origin))
            else:
                self.latest.append((ns, h, layers))

    def close(self):
        self.child.terminate()
        self.child.wait()
        self.thread.join()
        self.child.stdout.close()

# Releases are flat and immutable. Expose this process's plugin to pluginlib
# without installing into the shared ROS distribution.
_plugin = None


def configure_layer(config):
    import os
    from pathlib import Path
    from tempfile import TemporaryDirectory
    global _plugin
    if _plugin is None:
        tmp = TemporaryDirectory(prefix='as2-costmap-')
        root = Path(tmp.name)
        index = root/'share/ament_index/resource_index'
        for kind, content in [('packages', ''), ('nav2_costmap_2d__pluginlib__plugin', 'layer.xml')]:
            folder = index/kind
            folder.mkdir(parents=True)
            (folder/'as2_terrain').write_text(content)
        (root/'lib').mkdir()
        (root/'lib/libas2_layer.so').symlink_to(Path(__file__).with_name('libas2_layer.so').resolve())
        (root/'package.xml').write_text('<package><name>as2_terrain</name></package>')
        (root/'layer.xml').write_text('<library path="as2_layer"><class type="as2::TerrainLayer" '
                                      'base_class_type="nav2_costmap_2d::Layer"/></library>')
        os.environ['AMENT_PREFIX_PATH'] = tmp.name + os.pathsep + os.environ['AMENT_PREFIX_PATH']
        _plugin = tmp
    for name in ('local_costmap', 'global_costmap'):
        params = config[name][name]['ros__parameters']
        params['obstacle_layer'] = {'plugin': 'as2::TerrainLayer'}
