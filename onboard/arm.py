"""Arm one bounded recording after loss of the wired SSH heartbeat. No motion commands."""
from pathlib import Path
import os
import re
import sys
import time


def wait_for_loss(path, clock=time.monotonic, sleep=time.sleep):
    start = last = clock()
    previous = path.stat().st_size
    beats = 0
    while clock()-start < 240:
        sleep(.25)
        size = path.stat().st_size
        if size != previous:
            previous = size
            last = clock()
            beats += 1
            if beats == 3:
                print("ARMED", flush=True)
        elif clock()-last > 4:
            return beats >= 3 and path.read_text().splitlines()[-1:] == ["beat"]
    return False


if __name__ == '__main__':
    mode = sys.argv[2] if len(sys.argv) == 3 else 'record'
    if mode not in ('record', 'body', 'paced', 'paced-body'):
        raise SystemExit('invalid mode')
    if not re.fullmatch('logs/link-[A-Za-z0-9]{6}', sys.argv[1]):
        raise SystemExit('invalid session')
    if wait_for_loss(Path(sys.argv[1])):
        print("LINK LOST: starting 120 s sensor capture", flush=True)
        os.execl('/bin/bash', 'bash', 'current/env.sh', mode, '120')
    print("EXPIRED", flush=True)
