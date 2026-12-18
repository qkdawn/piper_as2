"""Store operator-supplied mounting data separately from navigation tuning."""
import json
import os
from pathlib import Path
import secrets

from nav_sensors import rigid


def filename():
    root = os.environ.get('AS2_HOME')
    return (Path(root) if root else Path.home()/'as2_platform')/'config/navigation-frames.json'


def validate(values):
    if not isinstance(values, list) or len(values) != 7 or any(type(v) not in (float, int) for v in values):
        raise ValueError('安装变换需要七个实测数值：x y z qx qy qz qw')
    rigid(values)
    return [float(v) for v in values]


def load():
    path = filename()
    if path.is_file():
        doc = json.loads(path.read_bytes())
        if not isinstance(doc, dict):
            raise ValueError('安装参数文件格式无效')
        if doc.get('parent') != 'base_footprint' or doc.get('child') != 'body':
            raise ValueError('安装参数坐标系应为 base_footprint 到 body')
        return validate(doc['transform']), 'operator'
    text = os.environ.get('AS2_NAV_BASE_FROM_BODY')
    return (validate(json.loads(text)), 'environment') if text else (None, None)


def save(values):
    values = validate(values)
    path = filename()
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = dict(parent='base_footprint', child='body', units='m', quaternion='xyzw', transform=values)
    temp = path.with_name('.navigation-frames-'+secrets.token_hex(8)+'.tmp')
    try:
        temp.write_text(json.dumps(doc, allow_nan=False), encoding='utf8')
        if path.exists():
            previous = path.with_suffix('.previous.json')
            previous.write_bytes(path.read_bytes())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    return values
