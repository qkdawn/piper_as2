"""Sensor allowlist. Import official IDL only in the isolated DDS worker."""

from pathlib import Path
import sys
from dataclasses import dataclass
from importlib.metadata import version
from cyclonedds.idl import IdlStruct, annotations, types
from rosbags.typesys import Stores, get_typestore

if version("cyclonedds") != "0.10.2":
    raise RuntimeError("Use the validated Python 3.10 / CycloneDDS 0.10.2 environment")
root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root / ".cache/sdk2py"))
from unitree_sdk2py.idl import unitree_go, unitree_hg, sensor_msgs, std_msgs, geometry_msgs, nav_msgs

go = unitree_go.msg.dds_
hg = unitree_hg.msg.dds_
geom = geometry_msgs.msg.dds_
Header = std_msgs.msg.dds_.Header_
ROS = get_typestore(Stores.ROS2_FOXY)


@dataclass
@annotations.final
class Imu_(IdlStruct, typename="sensor_msgs.msg.dds_.Imu_"):
    header: Header
    orientation: geom.Quaternion_
    orientation_covariance: types.array[types.float64, 9]
    angular_velocity: geom.Vector3_
    angular_velocity_covariance: types.array[types.float64, 9]
    linear_acceleration: geom.Vector3_
    linear_acceleration_covariance: types.array[types.float64, 9]


@dataclass
@annotations.final
class JointState_(IdlStruct, typename="sensor_msgs.msg.dds_.JointState_"):
    header: Header
    name: types.sequence[str]
    position: types.sequence[types.float64]
    velocity: types.sequence[types.float64]
    effort: types.sequence[types.float64]


@dataclass
@annotations.final
class LaserScan_(IdlStruct, typename="sensor_msgs.msg.dds_.LaserScan_"):
    header: Header
    angle_min: types.float32
    angle_max: types.float32
    angle_increment: types.float32
    time_increment: types.float32
    scan_time: types.float32
    range_min: types.float32
    range_max: types.float32
    ranges: types.sequence[types.float32]
    intensities: types.sequence[types.float32]


@dataclass
@annotations.final
class Transform_(IdlStruct, typename="geometry_msgs.msg.dds_.Transform_"):
    translation: geom.Vector3_
    rotation: geom.Quaternion_


@dataclass
@annotations.final
class TransformStamped_(IdlStruct, typename="geometry_msgs.msg.dds_.TransformStamped_"):
    header: Header
    child_frame_id: str
    transform: Transform_


@dataclass
@annotations.final
class TFMessage_(IdlStruct, typename="tf2_msgs.msg.dds_.TFMessage_"):
    transforms: types.sequence[TransformStamped_]


CLOUD = "rt/utlidar/cloud_livox_mid360"
VIDEO = "rt/frontvideostream"
POINT = sensor_msgs.msg.dds_.PointCloud2_
ROBOT = {
    "rt/odom": nav_msgs.msg.dds_.Odometry_,
    "rt/imu": Imu_,
    "rt/joint_states": JointState_,
    "rt/tf": TFMessage_,
    "rt/tf_static": TFMessage_,
    "rt/scan": LaserScan_,
    CLOUD: POINT,
    "rt/utlidar/imu_livox_mid360": Imu_,
    "rt/utlidar/lidar_state": go.LidarState_,
    "rt/sportmodestate": go.SportModeState_,
    "rt/lf/sportmodestate": go.SportModeState_,
    "rt/lowstate": hg.LowState_,
    "rt/lowstate_raw": hg.LowState_,
    "rt/lf/lowstate": hg.LowState_,
    "rt/secondary_imu": hg.IMUState_,
    "rt/lf/secondary_imu": hg.IMUState_,
    "rt/lf/bmsstate": hg.BmsState_,
    "rt/lf/secondary_bmsstate": hg.BmsState_,
    "rt/lf/mainboardstate": hg.MainBoardState_,
    VIDEO: go.Go2FrontVideoData_,
    "rt/uwbstate": go.UwbState_,
    "rt/wirelesscontroller": go.WirelessController_,
    "rt/wirelesscontroller_unprocessed": go.WirelessController_,
    "rt/utlidar/robot_pose": geom.PoseStamped_,
    "rt/utlidar/range_info": geom.PointStamped_,
    "rt/uslam/frontend/cloud_world_ds": POINT,
    "rt/uslam/localization/cloud_world": POINT,
    "rt/uslam/navigation/global_path": POINT,
    "rt/uslam/frontend/odom": nav_msgs.msg.dds_.Odometry_,
    "rt/uslam/localization/odom": nav_msgs.msg.dds_.Odometry_,
    "rt/lio_sam_ros2/mapping/odometry": nav_msgs.msg.dds_.Odometry_,
}


def name(cls):
    return cls.__idl_typename__.replace(".", "::")


def ros_name(cls):
    return name(cls).replace("::msg::dds_::", "/msg/").rstrip("_")


def decode(cls, raw):
    if ros_name(cls) in ROS.types:
        return ROS.deserialize_cdr(raw, ros_name(cls))
    return cls.deserialize(raw)
