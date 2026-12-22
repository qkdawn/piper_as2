"""Transactional map transfer and lifecycle adapter for the onboard Nav2 launch.

The web catalog's grid is bottom-up. Nav2 receives a standard top-down PGM and
map_server YAML. Runtime readiness belongs to the injected localization launch,
not to the transfer acknowledgment or the process merely being alive.
"""

import base64
import binascii
import hashlib
import json
import math
from pathlib import Path
import re
import secrets
import shutil


MAP_ID = re.compile(r'(?:[0-9a-f]{32}|(?:pcd-)?[0-9a-f]{64})\Z')
SHA = re.compile(r'[0-9a-f]{64}\Z')


def identity(value):
    if not isinstance(value, str) or not MAP_ID.fullmatch(value):
        raise ValueError('无效的导航地图标识')
    return value


def decode_grid(document, map_id):
    if not isinstance(document, dict) or document.get('mapId') != map_id:
        raise ValueError('地图内容与请求标识不一致')
    grid = document.get('grid')
    if not isinstance(grid, dict):
        raise ValueError('缺少导航栅格')
    width, height = grid.get('width'), grid.get('height')
    if type(width) is not int or type(height) is not int or min(width, height) <= 0:
        raise ValueError('无效的地图尺寸')
    resolution, origin = grid.get('resolution'), grid.get('origin')
    if type(resolution) not in (int, float) or not math.isfinite(resolution) or resolution <= 0:
        raise ValueError('无效的地图分辨率')
    if (
        not isinstance(origin, list)
        or len(origin) != 3
        or any(type(x) not in (int, float) or not math.isfinite(x) for x in origin)
    ):
        raise ValueError('无效的地图原点')
    try:
        pixels = base64.b64decode(grid['pixels'], validate=True)
    except (KeyError, TypeError, ValueError, binascii.Error) as exc:
        raise ValueError('栅格像素编码无效') from exc
    if len(pixels) != width * height:
        raise ValueError('栅格像素数与尺寸不一致')
    header = f'P5\n{width} {height}\n255\n'.encode('ascii')
    top_down = b''.join(pixels[y * width : (y + 1) * width] for y in range(height - 1, -1, -1))
    # map_server trinary defaults preserve unknown gray 205. Resolution and
    # origin are copied unchanged from the catalog. No geometry comes from TF.
    metadata = dict(
        image='map.pgm',
        mode='trinary',
        resolution=resolution,
        origin=origin,
        negate=0,
        occupied_thresh=0.65,
        free_thresh=0.196,
    )
    return header + top_down, metadata


def install_map(upload):
    """Validate in staging. Publish the complete directory without touching the live stack."""
    if upload['nextOffset'] != upload['size']:
        raise ValueError('地图传输尚未完成')
    folder = upload['folder']
    bundle = (folder / 'bundle.json').read_bytes()
    if hashlib.sha256(bundle).hexdigest() != upload['sha']:
        raise ValueError('地图传输摘要不一致')
    try:
        document = json.loads(bundle)
    except (ValueError, UnicodeError) as exc:
        raise ValueError('导航地图内容不是有效 JSON') from exc
    pgm, metadata = decode_grid(document, upload['mapId'])
    cloud = document.get('cloud')
    if cloud is not None:
        if not isinstance(cloud, dict) or cloud.get('format') != 'pcd':
            raise ValueError('必须提供原始 PCD 定位地图')
        try:
            raw = base64.b64decode(cloud['data'], validate=True)
        except (KeyError, ValueError, binascii.Error) as exc:
            raise ValueError('定位地图编码无效') from exc
        if hashlib.sha256(raw).hexdigest() != cloud.get('sha256'):
            raise ValueError('定位地图摘要不一致')
        (folder / 'map.pcd').write_bytes(raw)
    (folder / 'metadata.json').write_text(
        json.dumps(document.get('metadata', {}), allow_nan=False), encoding='utf8'
    )
    (folder / 'map.pgm').write_bytes(pgm)
    # JSON is a valid YAML subset, understood by the official map_server.
    (folder / 'map.yaml').write_text(json.dumps(metadata, allow_nan=False), encoding='utf8')
    (folder / 'manifest.json').write_text(
        json.dumps(dict(mapId=upload['mapId'], sha=upload['sha'])), encoding='utf8'
    )
    target = folder.parent / upload['mapId']
    if target.exists():
        manifest = json.loads((target / 'manifest.json').read_text())
        if manifest.get('sha') != upload['sha']:
            raise ValueError('同一地图标识已有不同内容，原地图保留')
        shutil.rmtree(folder)
    else:
        folder.rename(target)


class MapRuntime:
    """Receive commands, then launch validated files through a supplied hook.

    launcher(directory, map_id) returns an object with snapshot() and close().
    snapshot phase must be localizing, ready, or error. Only ready assigns the
    current map identity. Exceptions are surfaced to the task bridge as errors.
    """

    def __init__(self, root, launcher):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.launcher = launcher
        self.error = ''
        self.candidate_map_id = None
        self.runtime_map_id = None
        self.runtime = None
        self.upload = None
        self.runtime_status = {}

    @property
    def active_map_id(self):
        if self.runtime_status.get('phase') == 'ready':
            return self.runtime_map_id
        return None

    def refresh(self):
        if self.runtime is None or self.upload is not None:
            return
        try:
            status = self.runtime.snapshot()
            if not isinstance(status, dict) or status.get('phase') not in ('localizing', 'ready', 'error'):
                raise ValueError('机载导航运行状态无效')
            self.runtime_status = status
            self.error = status.get('error', '')
        except Exception as exc:
            self.error = str(exc)
            self.runtime_status = dict(phase='error', error=self.error)

    def snapshot(self):
        self.refresh()
        upload = None
        if self.upload:
            upload = {key: self.upload[key] for key in ('mapId', 'size', 'sha', 'nextOffset')}
        phase = 'loading' if upload else self.runtime_status.get('phase', 'idle')
        return dict(
            phase=phase,
            mapId=self.active_map_id,
            candidateMapId=self.candidate_map_id,
            upload=upload,
            error=self.error,
            runtime=self.runtime_status,
        )

    def command(self, data):
        try:
            op = data['op']
            if op == 'map_begin':
                self.begin(data)
            elif op == 'map_chunk':
                self.chunk(data)
            elif op == 'map_commit':
                self.commit(data)
            else:
                raise ValueError('不支持的地图操作')
            self.error = ''
        except (ValueError, TypeError, KeyError, OSError) as exc:
            self.error = str(exc)
            raise ValueError(self.error) from exc
        return self.snapshot()

    def begin(self, data):
        map_id = identity(data['mapId'])
        size, digest = data['size'], data['sha']
        if type(size) is not int or size <= 0 or not isinstance(digest, str) or not SHA.fullmatch(digest):
            raise ValueError('地图传输大小或摘要无效')
        if self.upload and all(self.upload[k] == data[k] for k in ('mapId', 'size', 'sha')):
            return
        self.discard_upload()
        folder = self.root / ('.upload-' + secrets.token_hex(8))
        folder.mkdir()
        (folder / 'bundle.json').touch()
        self.upload = dict(mapId=map_id, size=size, sha=digest, nextOffset=0, folder=folder)
        self.candidate_map_id = map_id
        # An older sender expects offset zero. Reuse only by negotiation and
        # keep the normal commit path (including its digest and map checks).
        saved = self.root / map_id / 'bundle.json'
        if data.get('reuse') is True and saved.is_file() and saved.stat().st_size == size:
            if hashlib.sha256(saved.read_bytes()).hexdigest() == digest:
                shutil.copyfile(saved, folder / 'bundle.json')
                self.upload['nextOffset'] = size

    def chunk(self, data):
        upload = self.require_upload(data)
        offset = data['offset']
        try:
            raw = base64.b64decode(data['data'], validate=True)
        except (TypeError, ValueError, binascii.Error) as exc:
            raise ValueError('地图数据块编码无效') from exc
        if type(offset) is not int or offset < 0 or not raw or offset + len(raw) > upload['size']:
            raise ValueError('地图数据块范围无效')
        path = upload['folder'] / 'bundle.json'
        if offset < upload['nextOffset']:
            with path.open('rb') as stream:
                stream.seek(offset)
                if offset + len(raw) > upload['nextOffset'] or stream.read(len(raw)) != raw:
                    raise ValueError('重复地图数据块内容不一致')
            return
        if offset != upload['nextOffset']:
            raise ValueError('地图数据块不连续')
        with path.open('ab') as stream:
            stream.write(raw)
        upload['nextOffset'] += len(raw)

    def require_upload(self, data):
        if not self.upload or data.get('mapId') != self.upload['mapId']:
            raise ValueError('地图传输不存在或已变化')
        return self.upload

    def commit(self, data):
        # Lost commit acknowledgments must not launch a second runtime.
        if self.upload is None and data.get('mapId') == self.runtime_map_id and self.runtime is not None:
            return
        upload = self.require_upload(data)
        install_map(upload)
        self.upload = None
        self.start(upload['mapId'])

    def start(self, map_id):
        # Never run two map/TF publishers. Only a successful launch becomes
        # the reload target when mounting parameters change.
        folder = self.root / identity(map_id)
        self.stop()
        self.candidate_map_id = map_id
        try:
            self.runtime = self.launcher(folder, map_id)
        except Exception as exc:
            self.error = '机载导航启动失败：' + str(exc)
            self.runtime_status = dict(phase='error', error=self.error)
            raise ValueError(self.error) from exc
        self.runtime_map_id = map_id

    def reload(self):
        if self.upload:
            raise ValueError('请等待地图传输完成')
        if self.runtime_map_id:
            self.start(self.runtime_map_id)
            self.refresh()

    def stop(self):
        if self.runtime is not None:
            self.runtime.close()
        self.runtime = None
        self.runtime_status = {}
        self.error = ''

    def discard_upload(self):
        if self.upload:
            shutil.rmtree(self.upload['folder'])
            self.upload = None

    def close(self):
        self.discard_upload()
        self.stop()
        self.candidate_map_id = self.runtime_map_id = None
