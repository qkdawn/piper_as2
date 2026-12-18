"""Observation-only process resource measurements for the isolated experiment."""
import os
from pathlib import Path
import time


class TaskResources:
    def __init__(self, pids):
        self.pids = list(dict.fromkeys(pids))
        self.hz = os.sysconf('SC_CLK_TCK')
        self.started = time.monotonic()
        self.start_cpu = self.cpu()
        self.peak_pss = 0
        self.samples = 0
        self.next_sample = 0.
        self.sample()

    def cpu(self):
        total = 0
        for pid in self.pids:
            fields = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
            total += int(fields[11])+int(fields[12])
        return total/self.hz

    def sample(self):
        now = time.monotonic()
        if now < self.next_sample: return
        self.next_sample = now+.5
        total = 0
        for pid in self.pids:
            for line in Path(f'/proc/{pid}/smaps_rollup').read_text().splitlines():
                if line.startswith('Pss:'): total += int(line.split()[1])
        self.peak_pss = max(self.peak_pss, total/1024)
        self.samples += 1

    def result(self):
        return dict(wall_s=time.monotonic()-self.started, cpu_s=self.cpu()-self.start_cpu,
                    peak_pss_mib=self.peak_pss, samples=self.samples, processes=len(self.pids))
