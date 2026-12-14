"""PointCloud2 extraction shared with the macOS viewer."""

import numpy as np

ALL = {1: "i1", 2: "u1", 3: "i2", 4: "u2", 5: "i4", 6: "u4", 7: "f4", 8: "f8"}


def point_fields(message):
    """Named NumPy views of scalar PointCloud2 fields, respecting both strides."""
    width, height = message.width, message.height
    step, row = message.point_step, message.row_step
    raw = message.data
    if not isinstance(raw, (bytes, bytearray, np.ndarray, memoryview)):
        raw = bytes(raw)
    if row < width * step or len(raw) != height * row:
        raise ValueError("PointCloud2 的行宽与数据长度不一致")
    fields = {}
    for f in message.fields:
        if f.count != 1 or f.datatype not in ALL or not f.name or f.name == "_":
            continue
        dtype = np.dtype((">" if message.is_bigendian else "<") + ALL[f.datatype])
        if not 0 <= f.offset <= step - dtype.itemsize or f.name in fields:
            raise ValueError(f"PointCloud2 字段布局无效或重复 {f.name}")
        fields[f.name] = (np.ndarray((height, width), dtype, raw, f.offset, (row, step))
                          if width and height else np.empty((height, width), dtype))
    for axis in "xyz":
        if axis not in fields or fields[axis].dtype.kind != "f":
            raise ValueError(f"PointCloud2 缺少可用的 {axis} 浮点字段")
    return fields


def coordinates(fields, max_points, intensity=False):
    stride = max(1, (fields["x"].size + max_points - 1) // max_points)
    axes = ["x", "y", "z"]
    if intensity and "intensity" in fields:
        axes.append("intensity")
    with np.errstate(over="ignore", invalid="ignore"):
        xyz = np.column_stack([fields[k].ravel()[::stride] for k in axes]).astype("<f4", copy=False)
    return xyz[np.isfinite(xyz[:, :3]).all(axis=1)]


def cloud_values(message, max_points, intensity=False):
    return coordinates(point_fields(message), max_points, intensity)


def cloud_xyz(message, max_points):
    return cloud_values(message, max_points)
