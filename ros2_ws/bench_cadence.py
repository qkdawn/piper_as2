"""Reconcile timed MPPI calls with observed TwistStamped messages."""
import numpy as np


def cadence(log, nav):
    # Each completed or explicitly cancelled FollowPath publishes one stop.
    # Never infer a station boundary from a delay: it might be a real stall.
    legs = log.replace("Cancellation was successful. Stopping the robot.",
                       "Reached the goal!").split("Reached the goal!")
    counts = [leg.count("AS2_MPPI_NS ") for leg in legs[:-1]]
    # An already satisfied FollowPath emits only its terminal stop. Keep
    # that one-message leg in the reconciliation, with zero intervals.
    if (not any(counts) or "AS2_MPPI_NS " in legs[-1] or "Received a goal," in legs[-1]
            or any(leg.count("Received a goal,") != 1 for leg in legs[:-1])
            or sum(counts)+len(counts) != len(nav)):
        return None
    cuts = np.cumsum(np.asarray(counts)+1)[:-1]
    intervals = np.vstack([np.diff(group[:, 1:], axis=0)
                           for group in np.split(np.asarray(nav), cuts)])
    wall, sim = intervals.T
    if min(sim) < 0 or min(wall) < 0 or min(sum(sim), sum(wall)) <= 0:
        return None
    return dict(legIntervals=counts, activeHz=1./sim.mean(), wallHz=1./wall.mean(),
                duplicateStamps=int((sim < .000001).sum()),
                missedTicks=int(np.maximum(0, np.rint(sim*10)-1).sum()),
                irregular=int((np.abs(sim-.1) > 1e-6).sum()),
                wallP95Ms=float(np.percentile(wall*1000, 95)),
                wallP99Ms=float(np.percentile(wall*1000, 99)),
                wallMaxMs=float(max(wall)*1000))
