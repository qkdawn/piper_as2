"""One-way copy of allowlisted CDR into a loopback-only, dedicated DDS domain."""

from collections import Counter
import base64
from cyclonedds.domain import Domain, DomainParticipant
from cyclonedds.pub import DataWriter, ddspy_write
from cyclonedds.topic import Topic
from cyclonedds.qos import Qos, Policy
from .schema import ROBOT, std_msgs

LOCAL_DOMAIN = 67
LOCAL_XML = """<CycloneDDS><Domain><General>
<Interfaces><NetworkInterface address="127.0.0.1"/></Interfaces>
<AllowMulticast>false</AllowMulticast>
</General><Discovery><ParticipantIndex>auto</ParticipantIndex>
<MaxAutoParticipantIndex>6</MaxAutoParticipantIndex>
<Peers><Peer address="127.0.0.1"/></Peers></Discovery>
<Internal><SocketReceiveBufferSize min="4MB"/></Internal></Domain></CycloneDDS>"""
SENSORS = frozenset(
    [
        "rt/utlidar/cloud_livox_mid360",
        "rt/utlidar/imu_livox_mid360",
        "rt/lf/sportmodestate",
        "rt/lf/lowstate",
        "rt/lf/bmsstate",
        "rt/lf/mainboardstate",
        "rt/utlidar/lidar_state",
        "rt/uwbstate",
        "rt/lowstate",
        "rt/sportmodestate",
        "rt/secondary_imu",
        "rt/lf/secondary_imu",
        "rt/utlidar/robot_pose",
        "rt/uslam/frontend/odom",
        "rt/uslam/localization/odom",
        "rt/odom",
        "rt/imu",
        "rt/joint_states",
        "rt/tf",
        "rt/tf_static",
        "rt/scan",
        "rt/lf/secondary_bmsstate",
        "rt/lowstate_raw",
    ]
)


SPORT = {"rt/sportmodestate", "rt/lf/sportmodestate"}


def local_topic(topic):
    return "rt/cdr/" + topic[3:] if topic in SPORT else topic


def pack(topic, raw):
    # The stock bridge rejects the original SportModeState type object.
    # Only on loopback use an explicit std_msgs/String envelope, no CDR edits.
    if topic in SPORT:
        return std_msgs.msg.dds_.String_(base64.b64encode(raw).decode("ascii")).serialize()
    return raw


def unpack(topic, raw):
    if topic in SPORT:
        return base64.b64decode(std_msgs.msg.dds_.String_.deserialize(raw).data, validate=True)
    return raw


class Mirror:
    def __init__(self):
        self.domain = Domain(LOCAL_DOMAIN, LOCAL_XML)
        self.node = DomainParticipant(LOCAL_DOMAIN)
        self.writers = {}
        self.count = Counter()
        self.errors = Counter()

    def copy(self, t, raw, info):
        if t not in SENSORS or t not in ROBOT:
            return
        if t not in self.writers:
            topic = Topic(self.node, local_topic(t), std_msgs.msg.dds_.String_ if t in SPORT else ROBOT[t])
            self.writers[t] = DataWriter(
                self.node,
                topic,
                qos=Qos(
                    Policy.Reliability.Reliable(max_blocking_time=50000000),
                    Policy.History.KeepLast(3 if "cloud" in t else 100),
                ),
            )
        if ddspy_write(self.writers[t]._ref, pack(t, raw)) < 0:
            self.errors[t] += 1
        else:
            self.count[t] += 1
