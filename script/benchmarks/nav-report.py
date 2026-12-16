"""Compare isolated Lyrical runs. Optional explicit import into the workbench result catalog."""
import argparse
from html import escape
import json
import math
from pathlib import Path
from statistics import mean
import sys

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = ROOT/".cache/ros-lab/lyrical/bench/runtime"
COLORS = {"A": "#925328", "B": "#6955b8", "C": "#00786d", "C5": "#ba4a28"}


def records(batch):
    manifest = batch/"version.json"
    settings = json.loads(manifest.read_text("utf8"))["options"] if manifest.exists() else {}
    for i, row in enumerate(json.loads((batch/"report.json").read_text("utf8"))):
        row.setdefault("localResolution", settings.get("local_resolution"))
        row.setdefault("costScaling", settings.get("scaling"))
        case = row["case"]
        work = batch/f"{i:03}-{case}"
        path = work/"trace.json"
        data = json.loads(path.read_text()) if path.exists() else {}
        yield row, data, work


def entry(row, data, work):
    from sensors.patrol_store import Result

    start = row["startTick"]
    frames = [p for p in data["trace"] if p[0] >= start]
    if not frames or len(frames[0]) < 11:
        raise ValueError("This run predates localized traces")
    case = row["case"]
    velocities = {"cmd_vel": "monitor", "cmd_vel_nav": "nav", "cmd_vel_smoothed": "smoothed"}
    samples = [((tick-start)*.1, velocities[topic], *v) for tick, topic, *v in data["commands"] if tick >= start]
    samples.extend(((p[0]-start)*.1, "actual", *p[5:8]) for p in frames)
    samples.sort(key=lambda p: p[0])
    scene = case if not case.startswith("T") else ("bench-"+case if case[:3] in
            ("T06", "T07", "T08", "T09", "T10") else "arena")
    # Only the estimated trajectory enters the patrol library. Ground truth stays in the report.
    return Result(name=f"{work.parent.name} · {work.name}", environment="sim",
                  binding=dict(kind="scene", id=scene, name=scene, version=row["map"], frame="map"),
                  total=row["total"], completed=row["completed"], duration=(frames[-1][0]-start)*.1,
                  message=row.get("failure", ""), status="arrived" if row["passed"] else "failed",
                  track=[tuple(p[8:10]) for p in frames], plan=[tuple(p) for p in row["plan"]],
                  telemetry=[((p[0]-start)*.1, math.hypot(*p[5:7]), None, None) for p in frames],
                  commands=samples[:4096], truncated=len(samples)>4096,
                  evaluation={key: row[key] for key in row.get("metrics", [])},
                  contacts=row["contacts"], travel=row["distance"])


def plot(traces):
    points = [p for _, path in traces for p in path]
    if not points:
        return ""
    x, y = zip(*points)
    scale = min(420/max(.01, max(x)-min(x)), 220/max(.01, max(y)-min(y)))
    cx, cy = (min(x)+max(x))/2, (min(y)+max(y))/2
    def coords(p):
        return f"{230+(p[0]-cx)*scale:.1f},{130-(p[1]-cy)*scale:.1f}"
    paths = []
    for variant, path in traces:
        if path:
            line = " ".join(map(coords, path))
            paths.append(f'<polyline points="{line}" stroke="{COLORS[variant]}"/>')
            px, py = coords(path[-1]).split(",")
            paths.append(f'<circle cx="{px}" cy="{py}" r="3" fill="{COLORS[variant]}"/>')
    px, py = coords(points[0]).split(",")
    paths.append(f'<circle cx="{px}" cy="{py}" r="5" fill="white" stroke="#1c3238"/>')
    meters = next((m for m in (5., 2., 1., .5, .1, .05, .01) if scale*m <= 100), None)
    if meters:
        paths.append(f'<path d="M12 271 h{scale*meters:.2f}" stroke="#1c3238"/>'
                     f'<text x="{18+scale*meters:.2f}" y="275" fill="#1c3238" font-size="12">{meters:g} m</text>')
    chart = ('<svg viewBox="0 0 460 285" fill="none" stroke-width="2.5" stroke-opacity=".8">'
             + "".join(paths) + '</svg>')
    if max(x)-min(x) > 8*max(.01, max(y)-min(y)):
        bound = max(10, math.ceil(max(map(abs, y))*100)*10)
        lines = ['<path d="M48 28 H440 M48 130 H440 M48 232 H440" stroke="#c6d5da"/>']
        for offset, value in [(28, bound), (130, 0), (232, -bound)]:
            lines.append(f'<text x="42" y="{offset+4}" text-anchor="end" fill="#1c3238">{value}</text>')
        for variant, path in traces:
            if path:
                line = " ".join(f"{48+392*(a-min(x))/(max(x)-min(x)):.1f},{130-102000*b/bound:.1f}" for a,b in path)
                lines.append(f'<polyline points="{line}" stroke="{COLORS[variant]}"/>')
        chart += ('<svg viewBox="0 0 460 285" fill="none" stroke-width="2" font-size="13">'
                  + "".join(lines) + f'<text x="48" y="260" fill="#1c3238">放大纵轴 y (mm) · 横轴 x 从 {min(x):.2f} 至 {max(x):.2f} m</text></svg>')
    return '<div class="plots">'+chart+'</div>'


def diagnostics(runs):
    """Preserve unavailable measurements and distinguish warnings from overruns."""
    rows = []
    for row, _, work in runs:
        name = escape(work.parent.name) + " / " + work.name[:3]
        values = [row.get("seed") if row.get("mapping") != "fastlio" else None, row.get("localResolution"),
                  row.get("costScaling"), row.get("trackingRmseM"),
                  row.get("minScanClearanceM"), row.get("recoveries"), row.get("monitorStops"),
                  row.get("controlHz"), row.get("controlSamples"), row.get("controlP50Ms"), row.get("controlP95Ms"),
                  row.get("controlP99Ms"), row.get("controlTimeouts"), row.get("missedRateWarnings")]
        cells = "".join(f"<td>{x:.3f}</td>" if isinstance(x, float)
                        else f"<td>{x}</td>" if isinstance(x, int) else "<td>—</td>" for x in values)
        rows.append(f"<tr><td>{name}</td>{cells}</tr>")
    if not rows:
        return ""
    labels = ["批次 / 序号", "种子", "局部网格 m", "缩放", "RMSE m", "净距估计 m", "恢复", "监控停车",
              "输出 Hz", "样本", "P50 ms", "P95 ms", "P99 ms", "计算超时", "频率警告"]
    return ('<details open><summary>控制与避障诊断</summary><table><tr>'
            + "".join(f"<th>{label}</th>" for label in labels) + "</tr>"
            + "".join(rows) + "</table></details>")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batches", nargs="+")
    parser.add_argument("--html", type=Path, required=True)
    parser.add_argument("--catalog", action="store_true", help="append executed trials with localization data")
    args = parser.parse_args()
    groups, imports = {}, []
    for batch in args.batches:
        folder = RUNTIME/batch
        if folder.resolve().parent != RUNTIME.resolve():
            parser.error("expected a benchmark directory name")
        for row, data, work in records(folder):
            if args.catalog and "startTick" in row:
                sys.path.insert(0, str(ROOT/"web"))
                imports.append(entry(row, data, work))
            key = row["case"], row.get("map", ""), str(row.get("points", []))
            groups.setdefault(key, []).append((row, data.get("trace", []), work))
    html = ['''<!doctype html><html lang="zh"><meta charset="utf-8"><title>AS2 导航评测</title>
<style>body{max-width:1100px;margin:48px auto;padding:0 24px;font:15px/1.6 system-ui;color:#1c3238}
h1,h2{letter-spacing:.02em}h2{margin:0}section{overflow:auto;border-top:1px solid #b8caca;padding:24px 0;break-inside:avoid}
.plots{display:flex;gap:20px}svg{width:100%;min-width:0;max-width:460px;background:#f4f7f8;display:block;margin:16px auto}
table{border-collapse:collapse;width:100%;text-align:right;font-variant-numeric:tabular-nums}
details{margin-top:24px;font-size:13px}details td,details th{white-space:nowrap;padding:5px}summary{cursor:pointer;font-weight:bold}td,th{padding:7px;border-bottom:1px solid #deebec}td:first-child,th:first-child{text-align:left}
small{color:#63777b}strong{color:#a33c20}b{padding-right:14px}</style>
<h1>AS2 平面导航评测</h1><p>ROS 2 Lyrical · Nav2 1.5.2 · MuJoCo</p>
<p><b style="color:#925328">A 历史配置</b><b style="color:#6955b8">B 全向开放</b>
<b style="color:#00786d">C 全向与默认评价器</b></p>
<p>按用例、地图和目标分组。种子仅显示在历史栅格定位报告中。线条为仿真真值轨迹，横轴向右、纵轴向上，空心圆为起点，实心点为终点，各图等比例独立缩放。
用时按启动、运行与制动帧计，横移和倒退由机身速度积分。误差为末帧真值到最终目标的距离。T14 预期在预览时拒绝目标。
净距估计为最近激光距离减规划半径。频率警告来自控制器日志，计算耗时按调用统计。缺失值显示为 —。退出异常单独标记。</p>''']
    if any(r.get("profile") == "C" and r.get("localResolution") == .05
           for runs in groups.values() for r, _, _ in runs):
        html.append('<p><b style="color:#ba4a28">C 组局部栅格 5 cm</b>其余 C 组用绿色表示。具体参数见诊断表。</p>')
    for (case, version, points), runs in sorted(groups.items()):
        paths, rows, totals = [], [], {}
        for row, trace, work in runs:
            variant = work.parent.name[0]
            if variant == "C" and row.get("localResolution") == .05:
                variant = "C5"
            paths.append((variant, [p[2:4] for p in trace]))
            values = [row.get("distance"), row.get("error"), row.get("yaw")]
            values += ([.1*sum(p[1] in ("starting", "running", "braking") for p in trace),
                        .1*sum(abs(p[6]) for p in trace), .1*sum(max(0., -p[5]) for p in trace),
                        .1*sum(abs(p[7]) for p in trace)] if trace else [None]*4)
            status = "通过" if row["passed"] else "失败"
            if row.get("processCrashes"):
                status = "退出异常"
            elif not row["passed"]:
                status = escape(row.get("failure", "未达标"))
            if status != "通过":
                status = f"<strong>{status}</strong>"
            rows.append(f'<tr><td style="color:{COLORS[variant]}">{escape(work.parent.name)} / {work.name[:3]}</td>'
                        + "".join(f"<td>{v:.3f}</td>" if v is not None else "<td>—</td>" for v in values)
                        + f'<td>{row.get("contacts", "—")}</td><td>{status}</td></tr>')
            if row["passed"] and trace:
                totals.setdefault(work.parent.name, []).append(values)
        for name, values in totals.items():
            if len(values) > 1:
                rows.append(f"<tr><th>{escape(name)} 通过均值</th>" + "".join(
                    f"<th>{mean(col):.3f}</th>" if None not in col else "<th>—</th>" for col in zip(*values))
                    + "<th></th><th></th></tr>")
        labels = []
        for row, _, _ in runs:
            if row.get("mapping") != "fastlio":
                continue
            hint = row.get("registrationHint")
            label = "静止交接" if row.get("registrationSource") == "continuity" else (
                "初值辅助" if hint is not None else "盲定位")
            if row.get("initialEstimate"):
                est, truth = row["initialEstimate"], row["initialTruth"]
                d = math.dist(est[:2], truth[:2])
                a = abs(math.remainder(est[2]-truth[2], math.tau))
                label += f" · 初始误差 {100*d:.2f} cm / {math.degrees(a):.2f}° · {row['registrations']} 次配准"
            labels.append(f"<div>FAST-LIO2 + ICP · {label}</div>")
        html.append(f'<section><h2>{escape(case)}</h2><small>地图 {escape(version[:12])} · 目标 {escape(points.replace("None", "自主朝向"))}</small>'
                    + "".join(labels) + plot(paths) + '<table><tr><th>批次 / 序号</th><th>行程 m</th><th>误差 m</th><th>朝向 rad</th>'
                    + '<th>用时 s</th><th>横移 m</th><th>倒退 m</th><th>旋转 rad</th><th>接触步</th><th>结果</th></tr>'
                    + "".join(rows) + "</table>" + diagnostics(runs) + "</section>")
    args.html.write_text("".join(html)+"</html>", encoding="utf8")
    if imports:
        from sensors import patrol_store
        with patrol_store.transaction(write=True) as db:
            _, items = patrol_store.plan(db)
            for item in imports:
                patrol_store.append(db, items, item)
        print(f"Appended {len(imports)} run records")


if __name__ == "__main__":
    main()
