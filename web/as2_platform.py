"""Shared navigation for the local console and read-only sensor service."""

from pathlib import Path
import re

WEB = Path(__file__).resolve().parent
UI = WEB / "sensors" / "ui"
SENSORS = "http://127.0.0.1:8780"
DASHBOARD = "http://127.0.0.1:8765"
NAV = [
    ("", [
        ("/", "平台总览", "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z"),
    ]),
    ("设备", [
        ("/real", "真机控制", "M7 5h10q3 0 4 7l1 5q0 4-4 2l-3-3H9l-3 3q-4 2-4-2l1-5q1-7 4-7zM6 10.5h5M8.5 8v5M15 11h.1M18 9h.1"),
        ("/camera", "前置相机", "M3 6h12v12H3zM15 10l6-4v12l-6-4"),
    ]),
    ("数据", [
        ("collect", "实时采集", "M2 12h5l3-8 4 16 3-8h5"),
        ("replay", "本地回放", "M22 12A10 10 0 1 1 2 12a10 10 0 1 1 20 0M10 8l6 4-6 4Z"),
    ]),
    ("仿真", [
        ("/lab", "导航与遥操作", "M3 5l6-2 6 2 6-2v16l-6 2-6-2-6 2ZM9 3v16M15 5v16"),
        ("/simulation", "模拟控制", "M3 5h18v14H3zM6 9h1m3 0h1m3 0h1m3 0h.1M6 12h1m3 0h1m3 0h1m3 0h.1M8 15h8"),
        ("/pointcloud", "点云示例", "M12 3l9 5v9l-9 5-9-5V8zM3 8l9 5 9-5m-9 5v9M7 6l9 5"),
    ]),
]


def navigation(active, offline=False):
    sensor = active in ("collect", "replay")
    console, data = (DASHBOARD, "") if sensor else ("", SENSORS)
    html = [f'<aside class="rail"><a class="platform-logo" href="{console}/">'
            '<svg viewBox="0 0 40 40"><path d="M5 27V12L20 3l15 9v16l-15 9-9-5V17l9-5 9 5v8l-9 5"/></svg>'
            'Unitree AS2</a><nav aria-label="平台导航">']
    for label, items in NAV:
        if label:
            html.append(f'<span>{label}</span>')
        for key, title, icon in items:
            url = {"collect": data + "/", "replay": data + "/?replay=latest"}.get(key, console + key)
            current = ' aria-current="page"' if key == active else ""
            disabled = offline and key in ("/real", "/camera", "collect")
            target = 'aria-disabled="true" title="离线模式下不可用"' if disabled else f'href="{url}"'
            html.append(f'<a {target}{current}><svg aria-hidden="true" viewBox="0 0 24 24">'
                        f'<path d="{icon}"/></svg>{title}</a>')
    return "".join(html) + "</nav></aside>"


def sensor_page(replay, offline=False):
    active = "replay" if replay else "collect"
    title = "本地回放" if replay else "实时采集"
    return ((UI / "index.html").read_text(encoding="utf-8-sig")
            .replace("<!--RAIL-->", navigation(active, offline))
            .replace("<!--TITLE-->", title)
            .replace("<!--TWIN-->", (WEB / "twin-panel.html").read_text(encoding="utf-8-sig")).encode())


def recent_recordings():
    root = WEB.parent / "sensor-recordings"
    recordings = []
    for folder in sorted(root.glob("as2-*"), reverse=True):
        if not re.fullmatch(r"as2-\d{8}T\d{6}-\d{6}Z", folder.name):
            continue
        meta = folder / "metadata.yaml"
        if not meta.is_file() or folder.resolve().parent != root.resolve() or meta.is_symlink():
            continue
        try:
            text = meta.read_text(encoding="utf-8")
            duration = re.search(r"^  duration:\s+nanoseconds: (\d+)", text, re.M)
            count = re.search(r"^  message_count: (\d+)", text, re.M)
            if duration and count and (folder / (folder.name + ".db3")).is_file():
                recordings.append(dict(name=folder.name, seconds=int(duration[1])/1e9, count=int(count[1])))
        except (OSError, ValueError):
            continue
        if len(recordings) == 3:
            break
    return recordings
