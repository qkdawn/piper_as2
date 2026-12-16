"""IMU tie breaker for the isolated planar MuJoCo replay only."""
import numpy as np

from .arena_scene import SLIDE_GAIN
from .as2 import MASS


class ReplayPrior:
    """Short planar displacement estimate from a stationary global fix only."""

    def __init__(self, match, stamp_ns):
        self.last = stamp_ns
        self.xy = np.array(match[:2], dtype=float)
        self.yaw = match[2]
        self.velocity = np.zeros(2)
        self.elapsed = 0.

    def advance(self, imu, stamp_ns):
        if self.xy is None:
            return
        # Never integrate across skipped scans, resets or invalid samples.
        elapsed = (stamp_ns-self.last)*1e-9
        self.last = stamp_ns
        dt = np.diff(imu[:, 0])
        self.elapsed += dt.sum()
        if (self.elapsed > 25 or not np.isfinite(imu).all() or np.any(dt <= 0)
                or abs(elapsed-dt.sum()) > 1e-6):
            self.xy = None
            return
        headings = self.yaw + np.r_[0., np.cumsum(imu[1:-1, 3]*dt[:-1])]
        self.yaw = headings[-1] + imu[-1, 3]*dt[-1]
        c, s = np.cos(headings), np.sin(headings)
        ax, ay = imu[:-1, 4:6].T
        # MuJoCo reports acceleration before implicitfast applies the
        # velocity actuator derivative. Integrate the end-step velocity.
        dv = np.column_stack((c*ax-s*ay, s*ax+c*ay)) * (dt/(1+SLIDE_GAIN*dt/MASS))[:, None]
        speeds = self.velocity + dv.cumsum(axis=0)
        self.velocity = speeds[-1]
        self.xy += dt @ speeds
