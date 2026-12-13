"""Compare elapsed bag and device time in one completed onboard ROS 2 SQLite file."""
import argparse
import json
from pathlib import Path
import sqlite3
import struct

# Match the input limits in onboard/replay.py.
STREAMS = {
    "/utlidar/cloud_livox_mid360": ("PointCloud2", 150_000_000),
    "/utlidar/imu_livox_mid360": ("Imu", 20_000_000),
}


def summarize(rows, gap_limit):
    if len(rows) < 2:
        raise ValueError("need at least two samples per stream")
    start, device = rows[0]
    gaps = reversals = receive_reversals = 0
    worst = None
    first_second = None
    for (prev, stamp), (now, current) in zip(rows, rows[1:]):
        step = current - stamp
        gaps += step > gap_limit
        reversals += step <= 0
        receive_reversals += now < prev
        excess = now - prev - step
        if worst is None or excess > worst[0]:
            worst = excess, now - start
        if first_second is None and now - start - (current - device) >= 10**9:
            first_second = (now - start) / 1e9
    elapsed = rows[-1][0] - start
    span = rows[-1][1] - device
    valid = not (reversals or receive_reversals) and elapsed > 0
    return dict(samples=len(rows), bag_s=elapsed/1e9, device_s=span/1e9,
                device_gaps=gaps, device_nonincreasing=reversals, bag_backwards=receive_reversals,
                elapsed_difference_s=(elapsed-span)/1e9 if valid else None,
                first_plus_one_s_at_bag_s=first_second if valid else None,
                largest_step_excess_ms=worst[0]/1e6 if valid else None,
                largest_step_at_bag_s=worst[1]/1e9 if valid else None)


def analyze(path):
    streams = {name: [] for name in STREAMS}
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        sql = """SELECT t.name,t.type,t.serialization_format,m.timestamp,substr(m.data,1,12)
                 FROM messages m JOIN topics t ON m.topic_id=t.id
                 WHERE t.name IN (?,?) ORDER BY m.id"""
        for name, kind, fmt, received, header in db.execute(sql, tuple(STREAMS)):
            if (kind != "sensor_msgs/msg/" + STREAMS[name][0] or fmt != "cdr"
                    or not isinstance(header, bytes) or len(header) != 12 or header[:2] != b"\x00\x01"):
                raise ValueError(f"{name}: invalid type or CDR header")
            sec, ns = struct.unpack_from("<iI", header, 4)
            if sec < 0 or ns >= 10**9 or not isinstance(received, int):
                raise ValueError(f"{name}: invalid timestamp")
            streams[name].append((received, sec*10**9 + ns))
    finally:
        db.close()
    return {name: summarize(rows, STREAMS[name][1]) for name, rows in streams.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    try:
        print(json.dumps(analyze(parser.parse_args().file), indent=2))
    except (sqlite3.Error, ValueError, OSError) as error:
        parser.error(str(error))
