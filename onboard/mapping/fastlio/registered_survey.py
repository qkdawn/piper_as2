"""Feed time-matched FAST-LIO body scans to the shared planar RTAB-Map worker."""
import json
import math
import numpy as np
from scipy.spatial.transform import Rotation

from nav_calibration import load
from nav_sensors import rigid
from rtab_survey import RtabSurvey


def mounting():
    values, _ = load()
    if not values or values[2] <= 0:
        raise ValueError("Missing calibrated body height in config/navigation-frames.json")
    return rigid(values)


def xyz(msg):
    fields = {f.name: f for f in msg.fields}
    if (msg.header.frame_id != "body" or msg.is_bigendian or not msg.width or not msg.height
            or msg.row_step < msg.width*msg.point_step or len(msg.data) != msg.row_step*msg.height):
        raise ValueError("Invalid FAST-LIO body cloud")
    columns = []
    for axis in "xyz":
        f = fields[axis]
        if f.datatype != 7 or f.count != 1 or f.offset+4 > msg.point_step:
            raise ValueError("Expected float32 XYZ")
        columns.append(np.ndarray((msg.height,msg.width), dtype="<f4", buffer=msg.data,
                                  offset=f.offset, strides=(msg.row_step,msg.point_step)).ravel())
    points = np.column_stack(columns)
    if not np.isfinite(points).all():
        raise ValueError("Invalid registered points")
    return points


class RegisteredSurvey:
    def __init__(self, camera=None):
        mount = mounting()
        self.level = mount[:3,:3]
        self.graph = RtabSurvey(float(mount[2,3]), camera=camera)
        self.pending = {}
        self.paired = []
        self.compensate = camera is not None and camera.clock is not None
        self.previous = self.buffered = None

    def collect(self, stamp, index, value):
        pair = self.pending.setdefault(stamp, [None, None])
        if pair[index] is not None or len(self.pending)>64:
            raise ValueError("Unpaired FAST-LIO cloud or odometry")
        pair[index] = value
        if pair[0] is None or pair[1] is None:
            return
        row, points = self.pending.pop(stamp)
        if self.paired and self.paired[-1]>=stamp:
            raise ValueError("Out-of-order FAST-LIO pair")
        self.paired.append(stamp)
        if self.compensate:
            # Keep one future pose for a frame exposed after the scan.
            if self.buffered is not None:
                self.add(*self.buffered, following=row)
                self.previous = self.buffered[0]
            self.buffered = row, points
        else:
            self.add(row, points)

    def add(self, row, points, following=None):
        stamp = row[0]
        x,y,_ = self.level @ row[1:4]
        body = self.level @ Rotation.from_quat(row[4:]).as_matrix()
        # Heading follows the calibrated base forward axis, even with a tilted IMU.
        base = body @ self.level.T
        yaw = math.atan2(base[1,0],base[0,0])
        tilt = Rotation.from_rotvec([0,0,-yaw]).as_matrix() @ body
        view = tilt
        if self.compensate:
            view = (tilt, tuple(p for p in (self.previous, row, following) if p is not None))
        self.graph.add(stamp,(x,y,yaw),points @ tilt.T, view)

    def finish(self, output, rows, progress):
        if self.pending or self.paired != [row[0] for row in rows] or len(rows)<3:
            raise ValueError("Incomplete FAST-LIO pairs")
        if self.buffered is not None:
            self.add(*self.buffered)
            self.buffered = None
        points = self.graph.finish(output, progress)
        # Keep the original camera_init contract for the PCD and every trajectory stamp.
        # Interpolate the optimized planar correction between retained keyframes.
        keys = self.graph.stamps
        poses = np.loadtxt(output/"rays.txt",ndmin=2)
        if poses.shape != (len(keys),6) or not np.isfinite(poses).all():
            raise ValueError("RTAB trajectory and keyframe counts differ")
        indices = np.searchsorted(self.paired,keys)
        t = (np.asarray(self.paired,dtype=np.int64)-self.paired[0])*1e-9
        raw = np.asarray(rows,dtype=float)
        origins = raw[:,1:4] @ self.level.T
        body = self.level @ Rotation.from_quat(raw[:,4:]).as_matrix()
        base = body[indices] @ self.level.T
        angle = np.unwrap(poses[:,5]-np.arctan2(base[:,1,0],base[:,0,0]))
        yaw = np.interp(t,t[indices],angle)
        delta = Rotation.from_rotvec(np.column_stack((yaw*0,yaw*0,yaw))).as_matrix()
        shifted = np.einsum("nij,nj->ni",delta,origins)
        for axis in range(2):
            shift = poses[:,axis+2]-shifted[indices,axis]
            shifted[:,axis] += np.interp(t,t[indices],shift)
        rotations = Rotation.from_matrix(self.level.T @ delta @ body).as_quat()
        corrected = [[stamp,*pos,*q] for stamp,pos,q in zip(self.paired,shifted @ self.level,rotations)]
        (output/"fastlio-original.poses.json").write_text(json.dumps(rows))
        from lio_map import save_cloud
        colors = None
        if self.graph.mem.camera:
            camera = self.graph.mem.camera
            if len(camera.matches) != len(keys) or list(poses[:,1].astype(int)) != camera.counts:
                raise ValueError("Camera and optimized scan order differ")
            (output/"camera-pairs.json").write_text(json.dumps(dict(
                fields=["lio_ns", "camera_pts_ns", "residual_ns"], pairs=camera.matches)))
            colors = np.fromfile(self.graph.folder/"static.rgb", dtype="<u4")
        save_cloud(output,points @ self.level, colors)
        return corrected
