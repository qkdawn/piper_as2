"""Read-only RTAB-Map audit. Fault injection runs only on a disposable SQLite copy."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile


def audit(path):
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)) as c:
        c.execute("BEGIN")
        if c.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError(f"Failed integrity check: {path}")
        nodes, sessions, truth = c.execute(
            # RTAB-Map serializes a null transform as twelve zero floats.
            "SELECT count(*), count(distinct map_id), count(*) FILTER (WHERE "
            "ground_truth_pose != zeroblob(length(ground_truth_pose))) FROM Node").fetchone()
        scans = c.execute("SELECT count(*) FROM Data WHERE length(scan)>0").fetchone()[0]
        links = c.execute("""
            SELECT l.type, count(*), sum(a.map_id!=b.map_id)
            FROM Link l JOIN Node a ON l.from_id=a.id JOIN Node b ON l.to_id=b.id
            WHERE l.from_id<l.to_id GROUP BY l.type""").fetchall()
        return dict(map=path.parent.name, bytes=path.stat().st_size, nodes=nodes, sessions=sessions,
                    scans=scans, truth=truth, links={k:n for k,n,_ in links},
                    crossSession=sum(n for _,_,n in links))


def interrupt_copy(source):
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp)/"copy.db"
        with closing(sqlite3.connect(source.resolve().as_uri()+"?mode=ro", uri=True)) as src:
            with closing(sqlite3.connect(dest)) as copy:
                src.backup(copy)
                before = copy.serialize()
        # Process death after dirty pages spill, before commit. No power-loss claim.
        child = subprocess.run([sys.executable, "-c", """
import sqlite3,sys,os
c = sqlite3.connect(sys.argv[1])
c.execute("PRAGMA journal_mode=DELETE")
c.execute("PRAGMA synchronous=FULL")
c.execute("PRAGMA cache_size=2")
c.execute("BEGIN IMMEDIATE")
c.execute("UPDATE Data SET scan=zeroblob(length(scan))")
os._exit(31)
""", str(dest)], check=False)
        if child.returncode != 31 or not Path(str(dest)+"-journal").exists():
            raise RuntimeError("No interrupted journal")
        with closing(sqlite3.connect(dest)) as c:
            if c.execute("PRAGMA integrity_check").fetchone() != ("ok",) or before != c.serialize():
                raise RuntimeError("SQLite rollback did not restore the committed map")
        return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--interrupt-copy", action="store_true")
    args = parser.parse_args()
    paths = sorted(args.directory.glob("*/memory.db"))
    if not paths:
        parser.error("No revision databases found")
    for db in paths:
        report = audit(db)
        if args.interrupt_copy:
            report["rollback"] = interrupt_copy(db)
        print(json.dumps(report))
