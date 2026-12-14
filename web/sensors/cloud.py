"""PointCloud2 extraction shared with the macOS viewer."""

import numpy as np

COORDINATE_TYPES = {7: "f4", 8: "f8"}
ALL = {1: "i1", 2: "u1", 3: "i2", 4: "u2", 5: "i4", 6: "u4", **COORDINATE_TYPES}


def field_values(message, field):
    """Zero-copy view using the device layout, including row padding and byte order."""
    raw = message.data
    if not isinstance(raw, (bytes, bytearray, np.ndarray)):
        raw = bytes(raw)
    dtype = (">" if message.is_bigendian else "<") + ALL[field.datatype]
    return np.ndarray((message.height, message.width), dtype=dtype, buffer=raw,
                      offset=field.offset, strides=(message.row_step, message.point_step))


def cloud_values(message, max_points, intensity=False):
    fields = {field.name: field for field in message.fields}
    width, height = message.width, message.height
    point_step, row_step = message.point_step, message.row_step
    if row_step < width * point_step or len(message.data) != height * row_step:
        raise ValueError("PointCloud2 的行宽与数据长度不一致")
    coordinates = []
    stride = max(1, (width * height + max_points - 1) // max_points)
    axes = ["x", "y", "z"]
    if intensity and "intensity" in fields:
        axes.append("intensity")
    for axis in axes:
        field = fields.get(axis)
        if (
            field is None
            or field.count != 1
            or field.datatype not in (ALL if axis == "intensity" else COORDINATE_TYPES)
        ):
            raise ValueError(f"PointCloud2 缺少可用的 {axis} 浮点字段")
        dtype = np.dtype(ALL[field.datatype])
        if not 0 <= field.offset <= point_step - dtype.itemsize:
            raise ValueError(f"PointCloud2 的 {axis} 字段偏移超出单点布局")
        if not width or not height:
            return np.empty((0, len(axes)), dtype="<f4")
        values = field_values(message, field)
        coordinates.append(values.ravel()[::stride])

    with np.errstate(over="ignore", invalid="ignore"):
        xyz = np.column_stack(coordinates).astype("<f4", copy=False)
    valid = np.isfinite(xyz[:, :3]).all(axis=1)
    return xyz if valid.all() else xyz[valid]


def cloud_xyz(message, max_points):
    return cloud_values(message, max_points)
