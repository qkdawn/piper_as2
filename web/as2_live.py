"""AS2 WebRTC sport state and short, per-tab control permissions."""

from contextlib import suppress
from contextvars import ContextVar
from dataclasses import replace
from math import isfinite
import secrets
from threading import Lock, Thread, current_thread
from time import monotonic

from unitree_webrtc_sdk.core.channel import ChannelSubscriber
from unitree_webrtc_sdk.as2.sport.sport_state import fsm_name
from unitree_webrtc_sdk.rpc.internal import (
    RPC_ERR_CLIENT_API_DATA, RPC_ERR_CLIENT_API_NOT_MATCH, RPC_ERR_CLIENT_API_TIMEOUT,
    RPC_ERR_CLIENT_SEND, RPC_ERR_SERVER_API_NOT_IMPL,
)

from as2_control import ACTIONS, WALKING, Control, ControlError
from as2_motion import attitude_degrees, empty_sensor_frame, service_summary
from as2_webrtc import SportClient
from webrtc_server import Session


MAX_AGE = 0.5
LOWSTATE_MAX_AGE = 3.0  # ~1 Hz on the AS2 WebRTC bridge
LEASE = 1.5
request_lease = ContextVar("request_lease", default=None)
POSITION_ACTIONS = {key for key, action in ACTIONS.items() if action.method == "BodyPosition"}


class LiveControl(Control):
    """Only fresh, valid motion frames can authorize an action or another Move."""

    # The streaming topic has no speed_level field. Report acceptance only.
    actions = {k: replace(a, target=None) if a.method == "SpeedLevel" else a
               for k, a in ACTIONS.items()}

    def __init__(self, conn, sport):
        self.conn = conn
        self.sport = sport
        self.guard = Lock()
        self.owner = None
        self.allow_position = False
        self.position_error = ""
        self.until = self.received = 0.0
        self.frame = None
        self.issue = "等待运动状态订阅"
        self.diagnostic = ""
        self.sport_count = self.low_count = 0
        self.low_received = None
        self.low_rpy = None
        self.low_joints = 0
        self.low_sub = ChannelSubscriber("rt/lowstate", connection=conn)
        self.sub = ChannelSubscriber("rt/sportmodestate", connection=conn)
        self.low_sub.Init(self.receive_low)
        try:
            self.sub.Init(self.receive)
        except Exception:
            self.low_sub.Close()
            raise
        super().__init__("webrtc", lambda _: sport)

    def receive_low(self, msg):
        # The slow sensor topic is diagnostic only. It never refreshes control.
        motors = msg.get("motor_state") if isinstance(msg, dict) else None
        joints = 0
        if isinstance(motors, (list, tuple)):
            joints = sum(isinstance(m, dict) and type(m.get("q")) in (int, float)
                         and isfinite(m["q"]) for m in motors[:12])
        with self.guard:
            self.low_count += 1
            self.low_received = monotonic()
            self.low_joints = joints
            self.low_rpy = attitude_degrees(msg)

    def _low_snapshot(self):
        age = monotonic() - self.low_received if self.low_received is not None else None
        fresh = age is not None and age <= LOWSTATE_MAX_AGE and self.conn.is_connected
        return dict(frames=self.low_count, fresh=fresh,
                    age_ms=round(age * 1000) if age is not None else None,
                    rpy_deg=self.low_rpy if fresh else None,
                    joint_positions=self.low_joints if fresh else None)

    def receive(self, msg):
        # This callback runs on the SDK event loop. Never block on an RPC here.
        placeholder = False
        try:
            mode, progress = msg["mode"], float(msg["progress"])
            if type(mode) is not int or mode < 0 or not isfinite(progress) or progress < 0:
                raise ValueError
            if int(msg.get("error_code", 0)) != 0:
                raise ValueError
            state = dict(fsm_id=mode, fsm_name=fsm_name(mode), process_state=int(progress != 0))
            state["rpy_deg"] = attitude_degrees(msg)
            placeholder = empty_sensor_frame(msg)
        except (ValueError, KeyError, TypeError, OverflowError):
            state = None
        with self.guard:
            now = monotonic()
            self.sport_count += 1
            if state is None or placeholder or now - self.received > MAX_AGE:
                self.owner = None
            self.frame, self.received = state, now
            self.issue = "" if state else "运动状态缺失或设备报告错误"
            if state and placeholder:
                self.issue = "运动帧的时间戳、IMU 四元数和加速度全为零，控制已锁定。"

    def diagnose(self, client):
        # GetState may time out on this firmware. Never use its delayed answer to arm.
        try:
            client.SetTimeout(2)
            code, data = client.GetState()
            if code == 0 and isinstance(data, dict):
                self.diagnostic = "GetState 已返回，仍需连续状态帧"
            else:
                self.diagnostic = f"GetState 返回码 {code}" if code else "GetState 内容无效"
                if code == RPC_ERR_CLIENT_API_TIMEOUT and not self._closed.is_set():
                    self.diagnostic += " · " + service_summary(self.conn)
        except Exception as exc:
            self.diagnostic = "GetState 查询异常 " + type(exc).__name__

    def _fresh(self):
        now = monotonic()
        if not self.conn.is_connected or self._closed.is_set():
            self.issue = "WebRTC 通道已断开"
            self.frame = None
        if self.frame and now - self.received > MAX_AGE:
            self.issue = "运动状态已过期，控制已锁定"
            self.frame = None
        if not self.frame or now >= self.until:
            self.owner = None
        return self.frame

    def enable(self, allow_position=False):
        if not self._sdk.acquire(blocking=False):
            return 409, {"error": "请等待上一个动作结束"}
        try:
            with self._motion, self.guard:
                state = self._fresh()
                if self.issue:
                    return 409, {"error": self.issue}
                if not state or state["process_state"] or self._stop_required or self._current:
                    return 409, {"error": "请等待设备状态恢复且动作结束"}
                if self.owner:
                    return 409, {"error": "已有页面正在控制真机"}
                if allow_position and self.position_error:
                    return 422, {"error": self.position_error}
                self.allow_position = allow_position
                self.owner = secrets.token_urlsafe(24)
                self.until = monotonic() + LEASE
                return 200, {"lease": self.owner}
        finally:
            self._sdk.release()

    def disable(self, lease):
        with self.guard:
            if not lease or self.owner != lease:
                return
            self.owner = None
        # A pending jog also rechecks authorization before dispatch.
        with self._motion:
            self._stop_generation += 1
            self._retire_current_locked(monotonic())

    def permitted(self, lease):
        with self.guard:
            self._fresh()
            return bool(lease and self.owner == lease)

    def snapshot(self, lease=""):
        with self._motion, self.guard:
            state = self._fresh()
            mine = bool(lease and self.owner == lease)
            if mine:
                self.until = monotonic() + LEASE
            self._state = state
            payload = self._payload_locked()
            blocked = [] if mine and self.allow_position else sorted(POSITION_ACTIONS)
            payload["allowed"] = [key for key in payload["allowed"] if key not in blocked]
            if self.issue:
                payload["allowed"] = [key for key in payload["allowed"] if key == "stop"]
            problem = self.issue
            if self._stop_required:
                problem = "停止移动尚未确认，请检查设备并重试停止"
            elif not state and self.diagnostic and not self.received:
                problem += " · " + self.diagnostic
            elif self.owner and not mine:
                problem = "另一个页面已启用控制"
            return dict(payload, connected=bool(self.conn.is_connected), ip=self.conn.ip,
                        sport_frames=self.sport_count, lowstate=self._low_snapshot(),
                        armed=mine, warning=problem, unsupported=blocked,
                        position_error=self.position_error,
                        age_ms=round((monotonic()-self.received)*1000) if state else None)

    def command(self, name):
        if name in POSITION_ACTIONS:
            with self.guard:
                if not self.allow_position:
                    return 422, {"error": self.position_error or "本次控制未启用实验性机身平移"}
        return super().command(name)

    def _call(self, method, *args, timeout=1.0):
        if method == "StopMove":
            return super()._call(method, timeout=timeout)
        with self.guard:
            state = self._fresh()
            if not state:
                raise ControlError(self.issue)
            if method == "GetState":
                args[0].update(state)
                return
            if (not self.owner or state["process_state"] or
                    (current_thread() is not self._watchdog and request_lease.get() != self.owner)):
                raise ControlError("控制已锁定或动作尚未结束")
            mode = state["fsm_id"]
            if method == "BodyPosition" and not self.allow_position:
                raise ControlError("机身平移已锁定")
            if method == "Move":
                valid = mode in WALKING
            else:
                valid = any(a.method == method and a.args == args and mode in a.modes
                            for a in self.actions.values())
            if not valid:
                raise ControlError("当前 WebRTC 状态不允许此动作")
        try:
            super()._call(method, *args, timeout=timeout)
        except ControlError as exc:
            if method != "BodyPosition":
                raise
            with self.guard:
                if exc.code == RPC_ERR_SERVER_API_NOT_IMPL:
                    self.allow_position = False
                    self.position_error = "设备未实现 BodyPosition（3203），本次连接已禁用机身平移。"
                    raise ControlError(self.position_error, exc.code) from exc
                if exc.code in (None, RPC_ERR_CLIENT_API_TIMEOUT, RPC_ERR_CLIENT_SEND,
                                 RPC_ERR_CLIENT_API_DATA, RPC_ERR_CLIENT_API_NOT_MATCH):
                    self.owner = None
                    raise ControlError(f"{exc}，结果未知，控制已锁定。", exc.code) from exc
            raise

    def close(self):
        with self.guard:
            self.owner = None
        super().close()
        with suppress(Exception):
            self.sub.Close()
        with suppress(Exception):
            self.low_sub.Close()


class LiveSession(Session):
    control = None

    def connect(self, target, key, source=""):
        super().connect(target, key, source)
        try:
            client = SportClient(connection=self.conn)
            client.Init()
            self.control = LiveControl(self.conn, self.sport)
            Thread(target=self.control.diagnose, args=(client,), daemon=True).start()
        except Exception:
            self.close()
            raise

    def status(self):
        control = self.control
        return control.snapshot() if control else {"connected": False}

    def close(self):
        control, self.control = self.control, None
        if control:
            control.close()
        super().close()
