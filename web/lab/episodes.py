"""Offline demonstrations: immutable, bounded snapshots, no session credentials."""
from copy import deepcopy
import json
import uuid


def normalized(packet):
    result = {k: packet[k] for k in ("frame", "mono", "space", "state")}
    for name in ("head", "left", "right"):
        hand = packet[name]
        if not hand["valid"] or not hand["tracked"]:
            result[name] = {"tracked": False}
            continue
        keys = ["pos", "quat", "tracked", "valid"]
        if name != "head":
            keys += ["stick", "stick_click", "primary", "secondary", "trigger", "squeeze"]
        result[name] = {key:hand[key] for key in keys}
    return result


class Episodes:
    LIMIT = 3000

    def __init__(self, directory):
        self.dir = directory
        self.active = False
        self.episode = None
        self.error = None

    def begin(self, lab):
        if self.active or self.error:
            raise ValueError("请先保存上次录制")
        self.dir.mkdir(exist_ok=True, parents=True)
        self.start = lab.now()
        self.episode = dict(schema=1, id=uuid.uuid4().hex, source="offline_kinematic",
                            scene=deepcopy(lab.maps.current), frames=[], physical_feedback=False,
                            units=dict(pose_m_rad="m,m,rad", body_delta="m,rad,rad",
                                       velocity="body m/s, m/s, rad/s", time="monotonic seconds"))
        self.active = True

    def capture(self, lab, op, packet=None):
        if not self.active:
            return
        x, y, yaw = lab.pose
        resolution = lab.maps.current["resolution"]
        sample = dict(t=round(lab.now()-self.start, 6), op=op, generation=lab.generation,
                      pose_m_rad=[(x+.5)*resolution, (y+.5)*resolution, yaw],
                      pose=lab.pose, source=lab.source, phase=lab.phase, task=lab.goal,
                      velocity=lab.velocity if lab.source not in ("idle", "route") else None,
                      transient=sorted(lab.obstacles), localized=lab.localized, reason=lab.reason,
                      quest=lab.quest.state(), input=normalized(packet) if packet is not None else None)
        self.episode["frames"].append(deepcopy(sample))
        if len(self.episode["frames"]) >= self.LIMIT or op in ("finish", "grant"):
            self.save()

    def save(self):
        self.active = False
        target = self.dir / (self.episode["id"]+".json")
        try:
            data = json.dumps(self.episode, ensure_ascii=False, allow_nan=False)
            tmp = target.with_suffix(".tmp")
            tmp.write_text(data, encoding="utf8")
            tmp.replace(target)
            self.error = None
        except (OSError, ValueError):
            self.error = "写入失败，请下载内存副本"

    def latest(self):
        if self.episode:
            return deepcopy(self.episode)
        files = [p for p in self.dir.glob("*.json") if len(p.stem) == 32
                 and not p.is_symlink() and p.is_file() and p.stat().st_size <= 32*2**20]
        if not files:
            raise ValueError("未找到演示记录")
        return json.loads(max(files, key=lambda p:p.stat().st_mtime_ns).read_text(encoding="utf8"))

    def status(self):
        return dict(active=self.active, error=self.error,
                    count=len(self.episode["frames"]) if self.episode else 0)


def training_arrays(doc):
    import numpy as np
    if (doc.get("source") != "offline_kinematic" or doc.get("schema") != 1 or
            doc.get("physical_feedback") is not False or not doc["frames"]):
        raise ValueError("expected offline demonstration")
    frames = doc["frames"]
    times = np.array([s["t"] for s in frames], dtype=float)
    if np.any(np.diff(times)<0):
        raise ValueError("time reversed")
    arms = [s["quest"]["arms"][0] for s in frames]
    arrays = dict(time_s=times, pose_m_rad=np.array([s["pose_m_rad"] for s in frames]),
                  body_delta=np.array([s["quest"]["body_delta"] for s in frames]),
                  piper=np.array([a["xyz_m"]+a["quat_xyzw"]+[a["gripper_fraction"]] for a in arms]),
                  velocity_mask=np.array([s["velocity"] is not None for s in frames]),
                  velocity=np.array([s["velocity"] or [0.,0.,0.] for s in frames]),
                  source=np.array([s["source"] for s in frames]), map_id=np.array(doc["scene"]["id"]),
                  physical_feedback=np.array(False))
    for key, width in (("pose_m_rad", 3), ("body_delta", 3), ("piper", 8), ("velocity", 3)):
        if arrays[key].shape != (len(times),width) or not np.isfinite(arrays[key]).all():
            raise ValueError("invalid "+key)
    if not np.isfinite(times).all():
        raise ValueError("invalid time")
    return arrays
