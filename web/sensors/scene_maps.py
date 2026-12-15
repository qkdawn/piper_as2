"""Read-only views of native Nav2 scene maps. No supervisor or ROS connection."""
from io import BytesIO
import json
import re
from zipfile import ZipFile, ZIP_DEFLATED

from starlette.responses import JSONResponse, Response

import walk
from lab.map_archive import source, version
from lab.mission import WORK
from lab.scenes import catalog
from resource_store import roots


def locations(scenes):
    for scene in scenes:
        folder = WORK/"arena" if scene["id"] == "arena" else WORK/"mines"/scene["id"]
        yield folder, scene, None
    for root in roots():
        for meta in (root/"scene-maps").glob("*/*/metadata.json"):
            key = meta.parent.parent.name
            if not re.fullmatch("[a-z0-9-]{1,64}", key):
                continue
            try:
                if meta.resolve() != meta or meta.stat().st_size > 4096:
                    continue
                row = json.loads(meta.read_bytes())
                yield meta.parent, dict(id=key, name=str(row["name"])), int(row["created"])
            except (OSError, TypeError, ValueError, KeyError):
                continue


def records(scenes, key=None):
    seen = set()
    for folder, scene, saved in locations(scenes):
        try:
            files, survey = source(folder)
            digest = version(scene, survey)
            if not digest or digest in seen or (saved is not None and folder.name != digest) or (key and key != "slam-"+digest):
                continue
            # There are also algorithm YAMLs alongside the map. Only read room.yaml / room.pgm.
            grid = walk.read_map(folder, preview=True, scene=True, include_pixels=bool(key))
            if grid["version"] != survey["id"]:
                continue
            created = saved if saved is not None else int((folder/"survey.json").stat().st_mtime*1000)
            res = grid["resolution"]
            label = scene["name"]
            meta = dict(id="slam-"+digest, type="map", mode="slam", name=label+" · SLAM "+digest[:7],
                        sceneId=scene["id"], scene=label, sceneVersion=survey["scene"], origin="sim",
                        originNote="场景建图记录与 YAML、PGM 摘要一致", originLocked=True, sceneLocked=True,
                        created=created, deleted=0, size=sum(map(len, files.values())), readonly=True,
                        version=digest, frame="map", format="PGM / YAML", algorithm="SLAM Toolbox",
                        params=dict(resolution=res), frames=survey.get("scans"), resolution=res,
                        dimensions=f"{grid['width']*res:g} × {grid['height']*res:g} m",
                        hasGrid=True, hasCloud=False, plannable=saved is None,
                        planReason="历史版本仅供复查，可导出栅格" if saved is not None else "")
            seen.add(digest)
            yield meta, dict(grid, version=digest), files
        except (KeyError, ValueError, OSError, TypeError):
            continue


def get(request):
    scenes = catalog()
    key = request.query_params.get("id")
    if not key:
        return JSONResponse(dict(items=[m for m, _, _ in records(scenes)],
                                 scenes=[dict(id=s["id"], name=s["name"]) for s in scenes]))
    for meta, grid, files in records(scenes, key):
        if key != meta["id"]:
            continue
        if request.query_params.get("export") == "1":
            data = BytesIO()
            with ZipFile(data, "w", ZIP_DEFLATED) as archive:
                for name in ("room.yaml", "room.pgm"):
                    archive.writestr(name, files[name])
            return Response(data.getvalue(), media_type="application/zip",
                            headers={"Content-Disposition": f'attachment; filename="{key}.zip"'})
        return JSONResponse(grid)
    return JSONResponse({"error": "场景地图不可用或版本已改变，请刷新资源库"}, 404)
