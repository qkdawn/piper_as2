"""Read-only diagnostics for AS2 motion services and attitude samples."""

from math import degrees, isfinite

from unitree_webrtc_sdk.as2.robot_state.robot_state_client import RobotStateClient
from unitree_webrtc_sdk.comm.motion_switcher.motion_switcher_client import MotionSwitcherClient


def service_summary(connection):
    """The selected mode may still be 'ai' after ai_sport has stopped."""
    parts = []
    try:
        supervisor = RobotStateClient(connection)
        supervisor.Init()
        supervisor.SetTimeout(1.5)
        code, services = supervisor.ServiceList()
        if code:
            parts.append(f"服务列表查询失败（{code}）")
        else:
            status = next((s.status for s in services if s.name == "ai_sport"), None)
            parts.append({0: "ai_sport 运行中", 1: "ai_sport 已停止"}.get(status, "ai_sport 状态未知"))
    except Exception:
        parts.append("服务列表不可用")
    try:
        switcher = MotionSwitcherClient(connection)
        switcher.Init()
        switcher.SetTimeout(1.5)
        code, mode = switcher.CheckMode()
        if not code and isinstance(mode, dict) and mode.get("name") in ("ai", ""):
            parts.append("已选 ai 模式" if mode["name"] else "未选择运动模式")
    except Exception:
        pass
    return " · ".join(parts)


def vector(data, key, size):
    value = data.get(key) if isinstance(data, dict) else None
    if (isinstance(value, (list, tuple)) and len(value) == size and
            all(type(x) in (float, int) and isfinite(x) for x in value)):
        return tuple(value)
    return None


def attitude_degrees(frame):
    """A zero roll, pitch and yaw can be valid. A zero quaternion cannot."""
    imu = frame.get("imu_state") if isinstance(frame, dict) else None
    quat = vector(imu, "quaternion", 4)
    rpy = vector(imu, "rpy", 3)
    if not quat or not rpy or not 0.9 <= sum(x*x for x in quat) <= 1.1:
        return None
    return [round(degrees(x), 2) for x in rpy]


def empty_sensor_frame(frame):
    """Recognise the observed placeholder even when the FSM itself is live."""
    imu, stamp = frame.get("imu_state"), frame.get("stamp")
    return (isinstance(stamp, dict) and stamp.get("sec") == stamp.get("nanosec") == 0
            and vector(imu, "quaternion", 4) == (0, 0, 0, 0)
            and vector(imu, "accelerometer", 3) == (0, 0, 0))
