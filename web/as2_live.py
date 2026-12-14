"""AS2 WebRTC sport state, per-tab ownership and expiring motion inputs."""

import asyncio
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from contextlib import suppress
from contextvars import ContextVar
from dataclasses import replace
from http.client import HTTPConnection, HTTPException
from itertools import product
import json
from math import isfinite, sqrt
import secrets
from threading import Lock, Thread, current_thread
from time import monotonic

from unitree_webrtc_sdk.core.channel import ChannelSubscriber
from unitree_webrtc_sdk.as2.sport.sport_state import fsm_name
from unitree_webrtc_sdk.rpc.internal import RPC_ERR_CLIENT_API_TIMEOUT, RPC_ERR_SERVER_API_NOT_IMPL

from as2_control import ACTIONS, DRIVE_SPEEDS, HOLD_SECONDS, POSE_PROFILES, WALKING, Control, ControlError, jog_axes
from as2_motion import SitStability, attitude_degrees, empty_sensor_frame, service_summary
from as2_video import PreviewBudget, VideoPreview
from as2_webrtc import AudioClient, SportClient
import as2_shortcuts as shortcuts
from webrtc_server import Session


MAX_AGE = 0.65  # seconds since the last sport frame
WAITING_FEEDBACK = "等待运动状态更新"
ATTITUDE_LIMIT = max(profile["limit"] for profile in POSE_PROFILES.values())
ATTITUDE_LEVELS = {step: step / 100 for step in range(-ATTITUDE_LIMIT, ATTITUDE_LIMIT + 1)}
LOWSTATE_MAX_AGE = 3.0  # ~1 Hz on the AS2 WebRTC bridge
LEASE = 1.5  # Input heartbeat only. Ownership is scoped to this connection.
request_lease = ContextVar("request_lease", default=None)
ESC_EXITS = {
    23: ("退出坐姿", "Sit", (False,)),
    13: ("恢复站立", "BalanceStand", ()),
    14: ("恢复站立", "BalanceStand", ()),
    15: ("恢复站立", "BalanceStand", ()),
    6: ("退出左倾", "LeftSideGait", (False,)),
    7: ("退出右倾", "RightSideGait", (False,)),
    8: ("退出倒立", "HandStand", (False,)),
    9: ("退出后腿站立", "BipedStand", (False,)),
}


def _live_jogs(speed):
    # Accept only named axes. Keep diagonal translation within the same speed
    # envelope as a single key, independently of the requested yaw rate.
    axes = jog_axes(*speed)
    jogs = {}
    for x, y, turn in product(("", "forward", "back"), ("", "left", "right"),
                              ("", "turn-left", "turn-right")):
        if not (x or y or turn):
            continue
        scale = sqrt(0.5) if x and y else 1.0
        name = "+".join(filter(None, (x, y, turn)))
        jogs[name] = (axes[x][0] * scale if x else 0.0,
                      axes[y][1] * scale if y else 0.0,
                      axes[turn][2] if turn else 0.0)
    return jogs


def _live_attitudes():
    # Compose fixed presets only. Zero angles keep Euler mode, unlike BalanceStand.
    actions = {}
    for pitch, yaw in product(("", "pitch-up", "pitch-down"), ("", "yaw-left", "yaw-right")):
        name = "+".join(filter(None, (pitch, yaw))) or "euler-neutral"
        angles = (0.0, ACTIONS[pitch].args[1] if pitch else 0.0, ACTIONS[yaw].args[2] if yaw else 0.0)
        actions[name] = replace(ACTIONS["pitch-up"], args=angles)
    return actions


class LiveControl(Control):
    """Only fresh, valid motion frames can authorize an action or another Move."""

    stop_ack_timeout = 1.0  # WebRTC reply budget in seconds, not a delay before sending.
    move_interval = 0.05  # 20 Hz target, with margin above the SDK's 10 Hz minimum.
    idle_read_confirms_stop = False  # A cached frame cannot acknowledge an in-flight StopMove.
    jog_profiles = {name: _live_jogs(speed) for name, speed in DRIVE_SPEEDS.items()}
    jogs = jog_profiles["fine"]

    # The streaming topic has no speed_level field. Report acceptance only.
    actions = {k: replace(a, target=None) if a.method == "SpeedLevel" else a
               for k, a in ACTIONS.items() if a.method not in ("BodyPosition", "Euler")}
    actions.update(_live_attitudes())

    def __init__(self, conn, sport):
        self.conn = conn
        self.sport = sport
        self.guard = Lock()
        self.owner = None
        self.seat_only = False
        self.pose_version = 0
        self.pose_since = 0
        self._sit = SitStability()
        self._saw_sit_entry = False
        self._sit_exit_until = 0
        self.input_epoch = 0
        self.input_reason = ""
        self.jog_permit = None
        self._move_loop = conn.loop if isinstance(conn.loop, asyncio.AbstractEventLoop) else None
        self._pending_move = None
        self._last_move = None
        self._move_gap_ms = self._move_wait_ms = None
        self._move_merged = 0
        self.running_key = None
        self.unavailable_keys = set()
        self.last_led = None
        # A long gesture must not hold the jog watchdog's lock or change
        # StopMove's timeout. Both clients reuse the existing WebRTC channel.
        self.key_sport = SportClient(connection=conn)
        self.stop_client = SportClient(connection=conn)
        self.stop_client.Init()
        self._stop_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="as2-stop")
        self._stop_job = None
        self._retry_at = 0
        self.audio = AudioClient(connection=conn)
        for client in (self.key_sport, self.audio):
            client.Init()
            client.SetTimeout(3)
        self.until = self.received = 0.0
        self.frame = None
        self.issue = "等待运动状态订阅"
        self.diagnostic = ""
        self.sport_count = self.low_count = 0
        self.low_received = None
        self.low_paused = False
        self.low_retry_at = 0.0
        self._low_lock = Lock()
        self.low_rpy = None
        self.low_joints = 0
        self.low_angles = None
        self.dds_low = None
        self.preview_budget = PreviewBudget(pause_gap=MAX_AGE)
        self.low_sub = ChannelSubscriber("rt/lowstate", connection=conn)
        self.sub = ChannelSubscriber("rt/sportmodestate", connection=conn)
        self.low_sub.Init(self.receive_low)
        try:
            self.sub.Init(self.receive)
        except Exception:
            self.low_sub.Close()
            raise
        super().__init__("webrtc", lambda _: sport)
        with suppress(ConnectionError, RuntimeError):
            self.preview_budget.watch_loop(conn.loop, self._closed, self._sample_link)

    def _sample_link(self, now):
        # Only change the optional subscription. Never touch the sport topic,
        # input lease, stop queue or the transport's retransmission settings.
        if self._closed.is_set() or not self.conn.is_connected:
            return
        budget = self.preview_budget
        with suppress(AttributeError, TypeError, IndexError, KeyError):
            budget.observe_channel(getattr(self.conn.datachannel, "channel", None), now)
        pause = self._dds_fresh(now) or now < budget.reduced_until
        if pause == self.low_paused or now < self.low_retry_at:
            return
        with self._low_lock:
            if self._closed.is_set():
                return
            with self.guard:
                if not pause and (self.owner or self.running_key or not self.frame or self.issue
                                  or self._transitioning(self.frame) or now - self.received > MAX_AGE
                                  or (budget.last_recovery is not None
                                      and now - budget.last_recovery < budget.stable_seconds)):
                    return
            # Subscribe/unsubscribe on the SDK loop outside the control locks.
            self.low_retry_at = now + 5
            if pause:
                self.low_sub.Close()
            else:
                self.low_sub.Init(self.receive_low)
            with self.guard:
                self.low_paused = pause
                self.low_received = self.low_rpy = None
                self.low_joints = 0
                self.low_angles = None

    @staticmethod
    def _transitioning(state):
        return state and state["process_state"] and state.get("sit_phase") != "held"

    def motion_busy(self):
        # A hint for the encoder only. Never acquire motion locks on the video path.
        return bool(self._current or self._stop_required or self.running_key
                    or self._transitioning(self.frame))

    def receive_low(self, msg):
        # The slow sensor topic is diagnostic only. It never refreshes control.
        motors = msg.get("motor_state") if isinstance(msg, dict) else None
        joints = 0
        if isinstance(motors, (list, tuple)):
            joints = sum(isinstance(m, dict) and type(m.get("q")) in (int, float)
                         and isfinite(m["q"]) for m in motors[:12])
        with self.guard:
            if self.low_paused:
                return
            self.low_count += 1
            self.low_received = monotonic()
            self.low_joints = joints
            self.low_angles = [m["q"] for m in motors[:12]] if joints == 12 else None
            self.low_rpy = attitude_degrees(msg)

    def watch_bridge(self):
        """Poll the local collector away from the robot's WebRTC event loop."""
        while not self._closed.is_set() and self.conn.is_connected:
            client = HTTPConnection("127.0.0.1", 8780, timeout=.4)
            start = monotonic()
            try:
                client.request("GET", "/lowstate")
                response = client.getresponse()
                if response.status == 200:
                    self.receive_bridge_low(start, json.loads(response.read(2048)))
            except (OSError, HTTPException, ValueError, OverflowError):
                pass
            finally:
                client.close()
            self._closed.wait(.25 if self.dds_low else 1)

    def receive_bridge_low(self, start, data):
        # Diagnostic data must never update motion feedback, permissions or input epochs.
        if not isinstance(data, dict) or data.get("robot") != self.conn.ip:
            return
        frames, tick = data.get("frames"), data.get("tick")
        age, angles = data.get("age_ms"), data.get("angles")
        if (type(age) is not int or age < 0 or type(frames) is not int or frames <= 0
                or type(tick) is not int or not isinstance(angles, list) or len(angles) != 12):
            return
        received = start - age / 1000
        rpy = attitude_degrees({"imu_state": data.get("imu")})
        if rpy is None or not 0 <= monotonic() - received <= LOWSTATE_MAX_AGE:
            return
        joints = sum(type(q) in (int, float) and isfinite(q) for q in angles)
        if not joints:
            return
        with self.guard:
            if self._closed.is_set() or (self.dds_low and (received <= self.dds_low[0] or tick == self.dds_low[4])):
                return
            self.dds_low = (received, frames, rpy, joints, tick, list(angles) if joints == 12 else None)

    def _dds_fresh(self, now):
        packet = self.dds_low
        return bool(packet and now - packet[0] <= LOWSTATE_MAX_AGE and self.conn.is_connected)

    def _low_snapshot(self):
        now = monotonic()
        if self._dds_fresh(now):
            received, frames, rpy, joints, _, angles = self.dds_low
            return dict(source="zenoh", frames=frames, fresh=True, paused=False,
                        joints_rad=angles,
                        age_ms=round((now-received)*1000), rpy_deg=rpy, joint_positions=joints)
        age = now - self.low_received if self.low_received is not None else None
        fresh = age is not None and age <= LOWSTATE_MAX_AGE and self.conn.is_connected
        return dict(source="webrtc", dds_lost=self.dds_low is not None,
                    frames=self.low_count, fresh=fresh, paused=self.low_paused,
                    age_ms=round(age * 1000) if age is not None else None,
                    rpy_deg=self.low_rpy if fresh else None,
                    joints_rad=self.low_angles if fresh and not self.low_paused else None,
                    joint_positions=self.low_joints if fresh else None)

    def receive(self, msg):
        # This callback runs on the SDK event loop. Never block on an RPC here.
        placeholder = fault = False
        try:
            fault = isinstance(msg, dict) and int(msg.get("error_code", 0)) != 0
            mode, progress = msg["mode"], float(msg["progress"])
            if fault or type(mode) is not int or mode < 0 or not isfinite(progress) or progress < 0:
                raise ValueError
            state = dict(fsm_id=mode, fsm_name=fsm_name(mode), process_state=int(progress != 0),
                         progress=progress)
            state["rpy_deg"] = attitude_degrees(msg)
            placeholder = empty_sensor_frame(msg)
        except (ValueError, KeyError, TypeError, OverflowError):
            state = None
        with self.guard:
            now = monotonic()
            self.sport_count += 1
            self.preview_budget.sport_frame(now)
            # A burst can arrive between polls. Invalidate input from before
            # the gap even when no status request observed the stale frame.
            self._check_gap(now)
            if not state or not self.frame or (mode, progress) != (self.frame["fsm_id"], self.frame["progress"]):
                self.pose_version += 1
                self.pose_since = now
                self._sit.reset()
                # A new connection or a recovered stream may already be seated.
                self._saw_sit_entry = bool(self.frame and self.frame["fsm_id"] in WALKING)
            if state and mode == 23 and not placeholder and self.conn.is_connected:
                if progress == 0:
                    state["sit_phase"] = "idle"
                elif now < self._sit_exit_until:
                    state["sit_phase"] = "exiting"
                elif progress != 1:
                    state["sit_phase"] = "entering"
                else:
                    quiet = self._sit.observe(msg, state["rpy_deg"], now)
                    if now - self.pose_since < 2:
                        state["sit_phase"] = "entering" if self._saw_sit_entry else "unverified"
                    else:
                        state["sit_phase"] = "held" if quiet else "unverified"
                if self.frame and self.frame.get("sit_phase") != state["sit_phase"]:
                    self.pose_version += 1
            else:
                self._sit.reset()
                if state and mode != 23:
                    self._sit_exit_until = 0
            if (fault or not self.conn.is_connected
                    or (self.seat_only and state and not placeholder and mode != 23)):
                self.owner = None
            elif (state is None or placeholder) and self.owner and self.until and not self.issue:
                self._pause_input("invalid")
            self.frame, self.received = state, now
            self.issue = "" if state else ("设备报告错误，控制已锁定" if fault else "运动帧无效，等待有效反馈")
            if state and placeholder:
                self.issue = "运动帧的时间戳、IMU 四元数和加速度全为零，等待有效反馈。"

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

    def _check_gap(self, now):
        # Never recycle the owner's secret on a missed heartbeat. A zero
        # deadline blocks input until the same page polls for a new epoch.
        if self.owner and self.until and now >= self.until:
            self._pause_input("heartbeat")
        if self.frame and now - self.received > MAX_AGE:
            if self.owner and self.until:
                self.input_epoch += 1
                self.input_reason = "feedback"
            self.frame = None
            self.issue = WAITING_FEEDBACK

    def _pause_input(self, reason):
        self.until = 0.0
        self.input_epoch += 1
        self.input_reason = reason

    def pause(self, permit):
        with self._motion, self.guard:
            # A late blur must never cancel a newer press or a different tab.
            if not self._matches_input(permit):
                return
            self._pause_input("focus")
            self._stop_generation += 1
            self._retire_current_locked(monotonic())

    def _fresh(self):
        now = monotonic()
        if not self.conn.is_connected or self._closed.is_set():
            dc = getattr(self.conn, "datachannel", None)
            reason = getattr(getattr(dc, "pub_sub", None), "connection_lost_reason", None)
            if isinstance(reason, str) and reason.startswith("no heartbeat response"):
                self.issue = "WebRTC 心跳超时，真机已断开，请重新连接"
            elif reason in ("ICE connection failed", "peer connection failed"):
                self.issue = "WebRTC 网络连接失败，请检查链路后重新连接"
            else:
                self.issue = "WebRTC 通道已断开"
            self.frame = None
            self.owner = None
        self._check_gap(now)
        return self.frame

    def _can_check_sit(self, state):
        # A persistent SIT flag is only a reason to query GetState, never
        # evidence on its own that the robot is ready to rise.
        return bool(state and not self.issue and state["fsm_id"] == 23 and state.get("progress") == 1
                    and state.get("sit_phase") != "exiting"
                    and self.received - self.pose_since >= 2)

    def _matches(self, state, target):
        # Confirm only the target of Sit(True). Keep the raw busy flag on
        # all other paths, including the ordinary action and jog gates.
        if target == ("fsm_id", 23) and state.get("fsm_id") == 23 and state.get("sit_phase") == "held":
            return True
        return super()._matches(state, target)

    def enable(self, seat_only=False):
        if not self._sdk.acquire(blocking=False):
            return 409, {"error": "请等待上一个动作结束"}
        try:
            with self._motion, self.guard:
                state = self._fresh()
                if self.issue:
                    return 409, {"error": self.issue}
                if seat_only and not self._can_check_sit(state):
                    return 409, {"error": "坐姿已变化，请刷新状态"}
                if (not state or (state["process_state"] and not seat_only)
                        or self._stop_required or self._current or self.running_key):
                    return 409, {"error": "请等待设备状态恢复且动作结束"}
                if self.owner:
                    return 409, {"error": "已有页面正在控制真机"}
                self.seat_only = seat_only
                self.owner = secrets.token_urlsafe(24)
                self.input_epoch = 0
                self.input_reason = ""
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

    def _matches_input(self, permit):
        return bool(self.owner and self.until and permit == (self.owner, str(self.input_epoch)))

    def _valid_input(self, permit, *, seat_exit=False):
        return not self.issue and self._matches_input(permit) and (not self.seat_only or seat_exit)

    def _escape_locked(self, state, mine):
        mode = state["fsm_id"] if state else None
        if (self._current or self._stop_required or not state or self.issue
                or mode not in range(27)):
            return {"kind": "stop", "label": "停止移动"}
        if self.running_key and shortcuts.KEYS.get(self.running_key, (None, None, None))[2] in ("jump", "flip", "gesture"):
            return {"kind": "lock", "label": "锁定控制" if mine else "控制已锁定"}
        if mode in WALKING:
            return {"kind": "stop", "label": "停止移动"}
        if (mine and mode in ESC_EXITS and not self.running_key
                and (not state["process_state"] or self._can_check_sit(state))):
            label, method, args = ESC_EXITS[mode]
            return dict(kind="exit", label=label, mode=mode, version=self.pose_version,
                        sdk=method + ("(False)" if args else "()"))
        if mode in (6, 7, 8, 9):
            return {"kind": "stop", "label": "停止移动"}
        return {"kind": "lock", "label": "锁定控制" if mine else "控制已锁定"}

    def _sit_check_error(self, held):
        try:
            started = monotonic()
            self.sport.SetTimeout(0.45)
            code, data = self.sport.GetState()
        except TimeoutError:
            return "坐姿查询超时（450 ms）"
        except Exception:
            return "坐姿查询失败"
        if code == RPC_ERR_CLIENT_API_TIMEOUT or monotonic() - started > .45:
            return "坐姿查询超时（450 ms）"
        if code != 0:
            return f"坐姿查询返回 SDK 错误 {code}"
        if not isinstance(data, dict) or data.get("fsm_id") is None or data.get("process_state") is None:
            return "坐姿查询缺少姿态或动作状态"
        if str(data["fsm_id"]) != "23" or data.get("fsm_name", "SIT") != "SIT":
            return "设备查询结果已不是坐姿"
        # This controller keeps process_state=1 for the entire seated hold.
        # Only allow the explicit Sit(False) request, never assume global idle.
        if held and str(data["process_state"]) == "1" and data.get("fsm_name") == "SIT":
            return ""
        if str(data["process_state"]) != "0":
            return "设备仍上报坐姿动作忙碌"
        return ""

    def escape_pose(self, permit, mode, version):
        # The client can only request the exact exit it displayed. Never
        # reinterpret an old Esc press as a new posture or an enter action.
        if not self._sdk.acquire(blocking=False):
            return 409, {"error": "另一个动作尚未结束，未切换姿态"}
        try:
            with self._motion, self.guard:
                state = self._fresh()
                if not self._valid_input(permit, seat_exit=mode == 23):
                    return 403, {"error": "控制已锁定或按键已失效"}
                if (self._escape_locked(state, True)["kind"] != "exit"
                        or state["fsm_id"] != mode or self.pose_version != version):
                    return 409, {"error": "姿态已变化或当前无法退出，请核对状态"}
                generation = self._stop_generation
                verify_sit = bool(state["process_state"])
            if verify_sit:
                reason = self._sit_check_error(state.get("sit_phase") == "held")
                if reason:
                    return 409, {"error": reason + "，未发送起身指令"}
            with self._motion, self.guard:
                state = self._fresh()
                if (not state or state["fsm_id"] != mode or self.pose_version != version
                        or generation != self._stop_generation or not self._valid_input(permit, seat_exit=mode == 23)
                        or self._escape_locked(state, True)["kind"] != "exit"):
                    return 409, {"error": "控制或姿态已变化，未执行退出"}
                label, method, args = ESC_EXITS[mode]
                if verify_sit:
                    if state.get("sit_phase") == "held" and monotonic() - self.received > self._sit.max_gap:
                        return 409, {"error": "坐姿反馈延迟，未发送起身指令"}
                    self._sit.reset()
                    self.pose_since = monotonic()
                    self._sit_exit_until = self.pose_since + 2
                    self.frame = dict(state, sit_phase="exiting")
                if self.seat_only:
                    self.owner = None
                else:
                    self._pause_input("escape")
                    self.pose_version += 1
                self._stop_generation += 1
            try:
                self._invoke(self.sport, method, *args, timeout=5.0)
            except ControlError as exc:
                return 502, {"error": str(exc), "acknowledged": False}
            return 200, {"acknowledged": True, "confirmed": False, "label": label}
        finally:
            self._sdk.release()

    def jog(self, direction, phase, token, profile="fine"):
        # A token-specific stop must still work while feedback is paused.
        if phase != "stop":
            with self.guard:
                if not self._fresh() or not self._valid_input(request_lease.get()):
                    return 403, {"error": "移动输入已失效"}
        return super().jog(direction, phase, token, profile)

    def steer(self, permit, token, revision, direction):
        # Only retarget a live hold. Never start, un-retire or queue a jog.
        with self._motion, self.guard:
            state = self._fresh()
            if not self._valid_input(permit) or permit != self.jog_permit:
                return 403, {"error": "换向输入已失效"}
            current = self._current
            now = monotonic()
            if (not state or self.issue or self.running_key or state["process_state"]
                    or state["fsm_id"] not in WALKING or self._stop_required
                    or not current or not current.renewable or current.token != token
                    or current.expires <= now or revision <= current.revision or direction not in self.jogs):
                return 409, {"error": "当前移动已结束或换向请求已过期"}
            current.revision = revision
            current.direction = direction
            current.expires = now + HOLD_SECONDS
            current.next_move = now
            if self._move_loop is not None:
                try:
                    self._schedule_move_locked(now)
                except ControlError as exc:
                    self._retire_current_locked(now)
                    return 502, {"error": str(exc)}
                current.next_move = now + self.move_interval
            return 200, {"acknowledged": True, "confirmed": False}

    def _schedule_move_locked(self, now):
        # At most one callback in the SDK loop. The current jog owns the
        # direction, so steering never leaves old velocity packets queued.
        pending = self._pending_move
        self._pending_move = (self._current, now)
        if pending is not None:
            self._move_merged += 1
            return
        try:
            self._move_loop.call_soon_threadsafe(self._dispatch_move)
        except RuntimeError as exc:
            self._pending_move = None
            raise ControlError("WebRTC 发送线程不可用") from exc

    def _dispatch_move(self):
        # Running on the SDK loop makes its no-reply Move publish inline.
        # Never block that loop behind HTTP or a stop request.
        if self._closed.is_set():
            return
        if not self._motion.acquire(blocking=False):
            self._move_loop.call_later(.001, self._dispatch_move)
            return
        try:
            jog, queued = self._pending_move
            self._pending_move = None
            if jog is None or self._current is not jog or self._stop_required:
                return
            with self.guard:
                state = self._fresh()
                now = monotonic()
                if (not state or self.issue or self.running_key or not self._valid_input(self.jog_permit)
                        or state["process_state"] or state["fsm_id"] not in WALKING or now >= jog.expires):
                    self._retire_current_locked(now)
                    return
                args = self.jog_profiles[jog.profile][jog.direction]
                try:
                    self._invoke(self.sport, "Move", *args, timeout=.15)
                except ControlError:
                    self._retire_current_locked(now)
                    self.issue = "移动指令发送失败，已取消本次按键"
                    return
                self._move_wait_ms = round((now - queued) * 1000)
                self._move_gap_ms = (round((now - self._last_move[1]) * 1000)
                                     if self._last_move and self._last_move[0] is jog else None)
                self._last_move = (jog, now)
                # Do not immediately repeat a delayed send on the next timer tick.
                jog.next_move = max(jog.next_move, now + self.move_interval / 2)
        finally:
            self._motion.release()

    def _queue_stop_locked(self):
        # Move dispatch and token retirement both hold _motion. Once retired,
        # no new Move may start until the single outstanding RPC succeeds.
        if self._stop_job is None:
            self._stop_job = self._stop_worker.submit(self._stop_rpc)
        return self._stop_job

    def _record_stop_locked(self, success):
        super()._record_stop_locked(success)
        self._stop_job = None
        self._retry_at = 0 if success else monotonic() + 0.25

    def _watch_stop(self):
        with self._motion:
            if (not self._closed.is_set() and self._stop_required
                    and self._stop_attempts < 3 and monotonic() >= self._retry_at):
                self._queue_stop_locked()

    def _stop(self, token=None):
        with self._motion:
            if self._closed.is_set():
                return 409, self._payload_locked(error="真机连接已关闭")
            if not self._request_stop_locked(token):
                return 200, self._payload_locked(acknowledged=False, confirmed=False,
                                                 stop_pending=self._stop_required)
            if token is None:
                with self.guard:
                    if self.owner and self.until:
                        self._pause_input("stop")
            job = self._queue_stop_locked()
        # Keep fast acknowledgements synchronous, but never tie HTTP to the
        # full WebRTC timeout. A 202 means queued, not accepted by the robot.
        try:
            job.result(timeout=0.05)
        except FutureTimeout:
            return 202, self._payload(acknowledged=False, confirmed=False, stop_pending=True)
        except ControlError as exc:
            return 502, self._payload(acknowledged=False, error=str(exc))
        return 200, self._payload(acknowledged=True, confirmed=False)

    def observation(self):
        """Read current telemetry without renewing a lease or advancing control state."""
        with self.guard:
            if self._closed.is_set() or not self.conn.is_connected:
                return {"connected": False}
            age = monotonic() - self.received
            sport = self.frame if not self.issue and age <= MAX_AGE else None
            low = self._low_snapshot()
            if not low["fresh"] or low["paused"]:
                low = {}
            return dict(connected=True, ip=self.conn.ip,
                        mode=sport["fsm_id"] if sport else None,
                        age_ms=round(age * 1000) if sport else None,
                        rpy_deg=(sport or {}).get("rpy_deg") or low.get("rpy_deg"),
                        joints_rad=low.get("joints_rad"))

    def snapshot(self, lease="", *, background=False):
        with self._motion, self.guard:
            state = self._fresh()
            mine = bool(lease and self.owner == lease)
            if mine and not background:
                self.until = monotonic() + LEASE
            ready = bool(state and not self.issue and not background)
            self._state = state
            payload = self._payload_locked()
            if self.issue or self.running_key or (mine and (self.seat_only or background)):
                payload["allowed"] = [key for key in payload["allowed"] if key == "stop"]
            payload["shortcut_busy"] = self.running_key
            payload["shortcut_unsupported"] = sorted(self.unavailable_keys)
            payload["shortcuts"] = [method for method in shortcuts.KEYS
                                    if mine and ready and self._key_ready(method, state)]
            problem = self.issue
            if mine and not state and self.issue == WAITING_FEEDBACK:
                problem = f"连接仍在，运动反馈已中断 {round((monotonic() - self.received) * 1000)} ms，动作暂停"
            if self._stop_required:
                problem = ("停止移动尚未确认，请检查设备并重试停止" if self._stop_attempts
                           else "正在停止移动")
            elif not state and self.diagnostic and not self.received:
                problem += " · " + self.diagnostic
            elif self.owner and not mine:
                problem = "另一个页面已启用控制"
            timing = self.preview_budget.stats(self.motion_busy())
            timing.update(move_gap_ms=self._move_gap_ms, move_wait_ms=self._move_wait_ms,
                          move_merged=self._move_merged)
            if timing.get("ice_route"):
                timing["ice_target_match"] = timing["ice_route"].endswith(" → " + self.conn.ip)
            return dict(payload, connected=bool(self.conn.is_connected), ip=self.conn.ip,
                        escape=self._escape_locked(state, mine), check_sit=self._can_check_sit(state),
                        seat_only=mine and self.seat_only,
                        stop_pending=self._stop_required, stop_failed=bool(self._stop_attempts),
                        sport_frames=self.sport_count, lowstate=self._low_snapshot(),
                        timing=timing,
                        armed=mine and ready, paused=mine and not ready,
                        input_epoch=self.input_epoch if mine else 0,
                        input_reason=self.input_reason if mine else "",
                        warning=problem,
                        age_ms=round((monotonic()-self.received)*1000) if self.sport_count else None)

    def _key_ready(self, method, state):
        if not state or self.issue or self.seat_only or method in self.unavailable_keys:
            return False
        if method == "PlayStop":
            return self.running_key != "PlayStop"
        return (not self.running_key and not self._current and not self._stop_required
                and not state["process_state"] and shortcuts.available(method, state["fsm_id"]))

    def shortcut(self, method, data, permit):
        if method not in shortcuts.KEYS:
            return 404, {"error": "未知快捷键"}
        # Reserve the command before releasing the SDK lock. The regular
        # dispatch path rechecks running_key before every non-stop call.
        if not self._sdk.acquire(blocking=False):
            return 409, {"error": "正在执行其他动作"}
        try:
            with self._motion, self.guard:
                state = self._fresh()
                if not self._valid_input(permit):
                    return 403, {"error": "快捷键已失效"}
                if not self._key_ready(method, state):
                    return 409, {"error": "当前状态不可用，请确认机器狗已停稳"}
                try:
                    args = shortcuts.arguments(method, data, state["fsm_id"])
                except ValueError as exc:
                    return 400, {"error": str(exc)}
                if method == "LedControl":
                    now = monotonic()
                    if self.last_led is not None and now - self.last_led < .2:
                        return 429, {"error": "请间隔至少 200 毫秒再调节头灯"}
                    self.last_led = now
                if method != "PlayStop":
                    self.running_key = method
        finally:
            self._sdk.release()
        try:
            client = self.key_sport if shortcuts.is_sport(method) else self.audio
            result = getattr(client, method)(*args)
            code, value = result if isinstance(result, tuple) else (result, None)
            if code == RPC_ERR_SERVER_API_NOT_IMPL:
                with self.guard:
                    self.unavailable_keys.add(method)
                return 422, {"error": f"设备未实现 {method}（3203），本次连接已禁用该接口"}
            if code != 0:
                return 502, {"error": f"{method} 返回 {code}，未确认执行结果"}
            if method == "GetState" and isinstance(value, dict):
                value = {k: value[k] for k in ("fsm_id", "fsm_name", "speed_level",
                         "auto_recovery_switch", "process_state") if k in value}
            return 200, {"acknowledged": True, "value": value}
        except Exception:
            return 502, {"error": f"{method} 未收到有效回执，请核实设备状态"}
        finally:
            if method != "PlayStop":
                with self.guard:
                    self.running_key = None

    def command(self, name):
        if name != "stop":
            with self.guard:
                if not self._fresh() or not self._valid_input(request_lease.get()):
                    return 403, {"error": "动作输入已失效"}
        return super().command(name)

    def attitude(self, levels):
        if (not isinstance(levels, dict) or set(levels) != {"pitch", "yaw"}
                or any(type(v) is not int or v not in ATTITUDE_LEVELS for v in levels.values())):
            return 400, {"error": "无效的姿态调节幅度"}
        with self.guard:
            if not self._fresh() or not self._valid_input(request_lease.get()):
                return 403, {"error": "姿态输入已失效"}
        angles = (0.0, ATTITUDE_LEVELS[levels["pitch"]], ATTITUDE_LEVELS[levels["yaw"]])
        action = replace(self.actions["euler-neutral"], args=angles)
        return self._execute_action(action, timeout=MAX_AGE)

    def _call(self, method, *args, timeout=1.0):
        if method == "StopMove":
            return self._invoke(self.stop_client, method, timeout=timeout)
        with self.guard:
            state = self._fresh()
            if not state:
                raise ControlError(self.issue)
            if method == "GetState":
                args[0].update(state)
                return
            watchdog = current_thread() is self._watchdog
            permit = self.jog_permit if watchdog else request_lease.get()
            if self.running_key or state["process_state"] or not self._valid_input(permit):
                raise ControlError("控制已锁定或动作尚未结束")
            mode = state["fsm_id"]
            if method == "Move":
                valid = mode in WALKING
                if valid and not watchdog:
                    self.jog_permit = permit
            elif method == "Euler":
                valid = (mode in self.actions["euler-neutral"].modes and len(args) == 3
                         and args[0] == 0 and all(v in ATTITUDE_LEVELS.values() for v in args[1:]))
            else:
                valid = any(a.method == method and a.args == args and mode in a.modes
                            for a in self.actions.values())
            if not valid:
                raise ControlError("当前 WebRTC 状态不允许此动作")
            if method == "Move" and self._move_loop is not None:
                self._schedule_move_locked(monotonic())
                return
        super()._call(method, *args, timeout=timeout)

    def close(self):
        with self.guard:
            self.owner = None
        with self._motion:
            self._closed.set()
        self._stop_worker.shutdown(wait=True)
        super().close()
        with suppress(Exception):
            self.sub.Close()
        with self._low_lock, suppress(Exception):
            self.low_sub.Close()


class LiveSession(Session):
    prefer_control_lan = True
    control = None
    preview = None
    use_bridge = False

    def connect(self, target, key, source=""):
        super().connect(target, key, source)
        try:
            client = SportClient(connection=self.conn)
            client.Init()
            self.control = LiveControl(self.conn, self.sport)
            if self.use_bridge:
                Thread(target=self.control.watch_bridge, name="as2-bridge-status", daemon=True).start()
            self.preview = VideoPreview(self.conn, self.control.preview_budget, self.control.motion_busy)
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
        preview, self.preview = self.preview, None
        if preview:
            preview.close()
        super().close()
