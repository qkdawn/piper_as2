"""Offline continuity checks for the AS2 LiDAR pair. No transport or replay publisher."""
from bisect import bisect_left, bisect_right
from collections import Counter
import numpy as np

CLOUD_TOPIC = "/utlidar/cloud_livox_mid360"
IMU_TOPIC = "/utlidar/imu_livox_mid360"
# Screening limits for these samples, independent of the live dashboard's alarm policy.
LIMIT_MS = {"cloud": 250, "imu": 20}


def timestamps(msg):
    fields = [f for f in msg.fields if f.name == "timestamp"]
    if len(fields) != 1:
        raise ValueError("timestamp_missing_or_ambiguous")
    f = fields[0]
    if f.datatype != 8 or f.count != 1 or not 0 <= f.offset <= msg.point_step - 8:
        raise ValueError("timestamp_layout")
    if not msg.height or not msg.width or msg.row_step < msg.width * msg.point_step:
        raise ValueError("empty_or_short_row")
    data = msg.data if isinstance(msg.data, (bytes, bytearray, np.ndarray)) else bytes(msg.data)
    if len(data) != msg.height * msg.row_step:
        raise ValueError("invalid_cloud_length")
    values = np.ndarray((msg.height, msg.width), dtype=">f8" if msg.is_bigendian else "<f8",
                        buffer=data, offset=f.offset, strides=(msg.row_step, msg.point_step))
    if not np.isfinite(values).all() or np.max(np.abs(values)) > 1e10:
        raise ValueError("timestamp_invalid_seconds")
    return values


def intervals(rows, key, limit):
    gaps = []
    counts = Counter()
    previous = None
    for row in rows:
        stamp = row[key]
        gap = None
        if stamp is not None and previous is not None:
            gap = (stamp - previous) / 1e6
            gaps.append(gap)
            reason = ("backwards" if gap < 0 else "duplicate" if gap == 0 else
                      "gap" if gap > limit else None)
            if reason:
                counts[reason] += 1
                row["issues"].append(key[:-3] + "_" + reason)
        row[key[:-3] + "_delta_ms"] = gap
        previous = stamp
    return dict(max_gap_ms=max(gaps, default=None), backwards=counts["backwards"],
                duplicates=counts["duplicate"], gaps=counts["gap"])


class Timeline:
    def __init__(self):
        self.rows = {"cloud": [], "imu": []}

    def add(self, topic, arrival, msg):
        kind = {CLOUD_TOPIC: "cloud", IMU_TOPIC: "imu"}.get(topic)
        if not kind:
            return
        rows = self.rows[kind]
        s = msg.header.stamp
        stamp = int(s.sec) * 10**9 + int(s.nanosec)
        issues = []
        if stamp <= 0 or not 0 <= s.nanosec < 10**9:
            issues.append("invalid_header")
            stamp = None
        row = dict(index=len(rows)+1, arrival_ns=int(arrival), device_ns=stamp, issues=issues)
        rows.append(row)
        if kind == "cloud":
            try:
                t = timestamps(msg)
                lo, hi = round(float(t.min()) * 1e9), round(float(t.max()) * 1e9)
                row["point_range_ns"] = [lo, hi]
                if stamp is None or abs(lo - stamp) > 250_000_000 or hi - lo > 250_000_000:
                    issues.append("point_clock_mismatch")
                if lo >= hi:
                    issues.append("point_time_flat")
            except ValueError as exc:
                issues.append(str(exc))

    def report(self):
        report = {}
        for kind, frames in self.rows.items():
            rows = [dict(r, issues=r["issues"].copy()) for r in frames]
            report[kind] = dict(count=len(rows), limit_ms=LIMIT_MS[kind],
                                device=intervals(rows, "device_ns", LIMIT_MS[kind]),
                                arrival=intervals(rows, "arrival_ns", LIMIT_MS[kind]), frames=rows)
        imu = sorted(r["device_ns"] for r in self.rows["imu"] if r["device_ns"] is not None)
        covered = 0
        for row in report["cloud"]["frames"]:
            row["imu_covered"] = False
            if row.get("point_range_ns") and not any(
                    x.startswith(("point_", "invalid_header")) for x in row["issues"]):
                lo, hi = row["point_range_ns"]
                a, b = bisect_right(imu, lo)-1, bisect_left(imu, hi)
                row["imu_inside"] = bisect_right(imu, hi) - bisect_left(imu, lo)
                if a < 0 or b >= len(imu):
                    row["issues"].append("imu_unbracketed")
                else:
                    gap = max(imu[i+1]-imu[i] for i in range(a, b)) / 1e6
                    row["imu_max_delta_ms"] = gap
                    if gap > LIMIT_MS["imu"]:
                        row["issues"].append("imu_internal_gap")
                    else:
                        row["imu_covered"] = True
                        covered += 1
        report["covered"] = covered
        report["issues"] = [dict(stream=k, index=r["index"], reasons=r["issues"])
                            for k in self.rows for r in report[k]["frames"] if r["issues"]]
        report["sufficient"] = min(len(rows) for rows in self.rows.values()) >= 2
        report["continuous"] = report["sufficient"] and not any(
            reason for i in report["issues"] for reason in i["reasons"]
            if not reason.startswith("arrival_"))
        return report
