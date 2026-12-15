"""Map-bound patrol definitions and immutable run snapshots in the local catalog."""
from contextlib import contextmanager
import json
import sqlite3
import time
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from resource_store import database, dump

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80, pattern=r"^[^\x00-\x1f]+$")]
Key = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
Coord = Annotated[float, Field(ge=-1e7, le=1e7)]


class Model(BaseModel):
    model_config = ConfigDict(strict=True, allow_inf_nan=False)


class Binding(Model):
    kind: Literal["scene", "grid"]
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")
    version: str = Field(pattern=r"^[a-f0-9]{64}$")
    frame: Literal["map"]
    name: Name


class Position(Model):
    name: Name
    x: Coord
    y: Coord
    yaw: float | None = Field(default=None, ge=-180, le=180)


class Point(Position):
    id: Key | None = None
    binding: Binding


class Stop(Model):
    pointId: Key | None = None
    point: Position | None = None
    action: Literal["arrive", "wait", "snapshot", "dwell"]


class Route(Model):
    name: Name
    id: Key | None = None
    binding: Binding
    stops: list[Stop] = Field(min_length=2, max_length=16)
    loops: int = Field(ge=1, le=8)


class Result(Model):
    name: Name
    binding: Binding
    routeId: Key | None = None
    status: Literal["arrived", "cancelled", "blocked", "failed", "paused", "completed", "interrupted"]
    environment: Literal["real", "sim"]
    completed: int = Field(ge=0, le=128)
    total: int = Field(ge=1, le=128)
    started: int | None = Field(default=None, ge=0, le=10**15)
    duration: float | None = Field(default=None, ge=0, le=1e9)
    message: str = Field(default="", max_length=500)
    track: list[tuple[Coord, Coord]] = Field(max_length=4096)


class Change(Model):
    revision: int = Field(ge=0)


class SavePoint(Change):
    op: Literal["point"]
    item: Point


class SaveRoute(Change):
    op: Literal["route"]
    item: Route


class Delete(Change):
    op: Literal["delete"]
    kind: Literal["point", "route", "result"]
    id: Key


class Append(Model):
    op: Literal["result"]
    item: Result


Command = Annotated[SavePoint | SaveRoute | Delete | Append, Field(discriminator="op")]


@contextmanager
def transaction(write=False):
    # Use the same local home as labels and jobs, even after a recording root changes.
    try:
        with database() as db:
            db.execute("CREATE TABLE IF NOT EXISTS patrol_plan(singleton INTEGER PRIMARY KEY CHECK(singleton=1),"
                       "revision INTEGER NOT NULL, doc BLOB NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS patrol_results(id TEXT PRIMARY KEY, doc BLOB NOT NULL, track BLOB NOT NULL)")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
    except sqlite3.Error as exc:
        raise OSError("巡检数据读写失败") from exc


def plan(db):
    row = db.execute("SELECT revision,doc FROM patrol_plan").fetchone()
    return (row[0], json.loads(row[1])) if row else (0, {"point": {}, "route": {}})


def catalog(db, revision, items):
    return dict(revision=revision, points=list(items["point"].values()), routes=list(items["route"].values()),
                results=[json.loads(raw) for raw, in db.execute("SELECT doc FROM patrol_results ORDER BY rowid DESC")])


def read(key=""):
    with transaction() as db:
        if not key:
            return catalog(db, *plan(db))
        row = db.execute("SELECT doc,track FROM patrol_results WHERE id=?", (key,)).fetchone()
        if not row:
            raise ValueError("找不到任务结果")
        return dict(json.loads(row[0]), track=json.loads(row[1]))


def same_map(a, b):
    return all(a[k] == b[k] for k in ("kind", "id", "version", "frame"))


def save(items, kind, data, *, inline=False):
    records = items[kind]
    key = data.get("id") or uuid4().hex
    binding = data["binding"]
    if data.get("id") and (key not in records or not same_map(binding, records[key]["binding"])):
        raise ValueError("原资产已移除，或地图版本和坐标系不匹配")
    names = {row["name"].casefold() for row in records.values()
             if key != row["id"] and same_map(row["binding"], binding)}
    if data["name"].casefold() in names:
        if not inline:
            raise ValueError("当前地图已有同名的" + ("巡检点" if kind == "point" else "路线") + "，请修改名称或直接选用")
        base, suffix = data["name"][:67], 2
        while f"{base} ({suffix})".casefold() in names:
            suffix += 1
        data["name"] = f"{base} ({suffix})"
    if kind == "point":
        if binding["kind"] == "scene" and max(abs(data["x"]), abs(data["y"])) > 3000:
            raise ValueError("巡检点超出仿真坐标范围")
    else:
        for stop in data["stops"]:
            if bool(stop.get("pointId")) == bool(stop.get("point")):
                raise ValueError("每站需选择一个巡检点或新建一点")
            if (binding["kind"] == "scene") != (stop["action"] == "dwell"):
                raise ValueError("所选地图不支持此到站动作")
            new = stop.pop("point", None)
            if new:
                # Inline points are committed with their route, never left behind on failure.
                stop["pointId"] = save(items, "point", dict(new, binding=binding), inline=True)["id"]
            point = items["point"].get(stop["pointId"])
            if not point or not same_map(point["binding"], binding):
                raise ValueError("巡检点不存在，或与路线的地图版本和坐标系不一致")
    records[key] = dict(data, id=key, updated=int(time.time()*1000))
    return records[key]


def remove(db, items, change):
    if change.kind == "result":
        if not db.execute("DELETE FROM patrol_results WHERE id=?", (change.id,)).rowcount:
            raise ValueError("任务结果已删除")
        return
    if change.kind == "point":
        for route in items["route"].values():
            if any(s["pointId"] == change.id for s in route["stops"]):
                raise ValueError(f"请先从路线「{route['name']}」中移除此巡检点")
    if not items[change.kind].pop(change.id, None):
        raise ValueError("原资产已删除")


def append(db, items, result):
    if result.completed > result.total or (result.status in ("arrived", "completed") and result.completed != result.total):
        raise ValueError("任务进度无效")
    if result.binding.kind == "scene" and result.environment != "sim":
        raise ValueError("仿真场景只可保存仿真结果")
    route = items["route"].get(result.routeId)
    if route and not same_map(route["binding"], result.binding.model_dump()):
        raise ValueError("执行记录与路线的地图版本不一致")
    data = result.model_dump(exclude={"track"}, exclude_none=True)
    data.update(id=uuid4().hex, created=int(time.time()*1000), samples=len(result.track))
    db.execute("INSERT INTO patrol_results VALUES(?,?,?)", (data["id"], dump(data), dump(result.track)))
    return data


def apply(change):
    with transaction(write=True) as db:
        revision, items = plan(db)
        if isinstance(change, Append):
            # Appending a completed run cannot overwrite another tab's route edits.
            return append(db, items, change.item)
        if change.revision != revision:
            raise ValueError("巡检点或路线已更新，请刷新后重新选择")
        saved = None
        if isinstance(change, Delete):
            remove(db, items, change)
        else:
            saved = save(items, change.op, change.item.model_dump())
        if not isinstance(change, Delete) or change.kind != "result":
            revision += 1
            db.execute("INSERT OR REPLACE INTO patrol_plan VALUES(1,?,?)", (revision, dump(items)))
        return dict(catalog(db, revision, items), saved=saved)
