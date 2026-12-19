"""Project FAST-LIO's uncompressed PCL records to the viewer's XYZ format."""
import numpy as np


def xyz(path):
    with path.open('rb') as src:
        fields = {}
        for _ in range(20):
            key, *values = src.readline(1024).split()
            fields[key] = values
            if key == b'DATA':
                break
        names = fields[b'FIELDS']
        n = int(fields[b'POINTS'][0])
        width = len(names)
        if (fields[b'DATA'] != [b'binary'] or names[:3] != [b'x', b'y', b'z']
                or fields[b'SIZE'] != [b'4'] * width or fields[b'TYPE'] != [b'F'] * width
                or fields[b'COUNT'] != [b'1'] * width or n <= 0
                or path.stat().st_size - src.tell() != n * width * 4):
            raise ValueError('invalid FAST-LIO binary PCD')
        points = np.memmap(path, dtype='<f4', mode='r', offset=src.tell(), shape=(n, width))
    result = np.array(points[:, :3], dtype='<f4', order='C', copy=True)
    if not np.isfinite(result).all():
        raise ValueError('nonfinite FAST-LIO coordinates')
    return result
