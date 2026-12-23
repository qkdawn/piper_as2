"""Pull a single downsampled factory scan at a time over the paired SSH tunnel."""
import shlex
from queue import Empty

import anyio
from starlette.websockets import WebSocketDisconnect

from communication.webrtc.ssh_relay import preview_target
from runtime.workers.worker_io import launch, read_lines, send_line, stop_worker
from scripts.deployment import ssh


# No recorder, map, navigation runtime or permanent service is required.
# Only this fixed program crosses SSH. Browser input is never passed to a shell.
_READER = """
import base64, select, sys, time
import numpy as np
import rclpy
from rclpy.qos import QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import PointCloud2
from profile_as2 import ros_node

def scan(msg):
    global frame
    fields = {f.name:f for f in msg.fields}
    if not msg.width or not msg.height:
        return
    columns = []
    for axis in 'xyz':
        f = fields[axis]
        if f.datatype != 7 or f.count != 1 or f.offset + 4 > msg.point_step:
            raise ValueError('Expected float32 XYZ')
        columns.append(np.ndarray((msg.height,msg.width), '>f4' if msg.is_bigendian else '<f4',
            buffer=msg.data, offset=f.offset, strides=(msg.row_step,msg.point_step)).ravel())
    xyz = np.column_stack(columns)
    xyz = xyz[np.isfinite(xyz).all(axis=1) & (xyz != 0).any(axis=1)]
    if len(xyz):
        # Same 36 KiB raw XYZ budget as the capture preview.
        if len(xyz) > 3072:
            xyz = xyz[np.linspace(0,len(xyz)-1,3072,dtype=int)]
        frame = base64.b64encode(xyz.astype('<f4',copy=False).tobytes()).decode('ascii')

with ros_node('as2_live_preview') as node:
    node.create_subscription(PointCloud2, '/utlidar/cloud_deskewed', scan,
        QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT))
    while select.select([sys.stdin],[],[],10)[0] and sys.stdin.readline():
        frame = ''
        deadline = time.monotonic()+1
        while not frame and time.monotonic()<deadline:
            rclpy.spin_once(node,timeout_sec=.1)
        print('XYZ '+frame,flush=True)
"""

_ENV = """set -e
source /opt/ros/foxy/setup.bash
source ~/cyclonedds_ws/install/local_setup.bash
source ~/unitree_ros2/cyclonedds_ws/install/local_setup.bash
export ROS_DOMAIN_ID=0 RMW_IMPLEMENTATION=rmw_cyclonedds_cpp OPENBLAS_NUM_THREADS=1
export CYCLONEDDS_URI='<CycloneDDS><Domain><General><Interfaces><NetworkInterface address="192.168.123.18"/></Interfaces><AllowMulticast>spdp</AllowMulticast></General></Domain></CycloneDDS>'
cd ~/as2_platform/current
exec nice -n 10 python3 -Bu -c """


def open_reader(target):
    command = 'bash -c ' + shlex.quote(_ENV + shlex.quote(_READER))
    return launch([ssh.SSH[0], *ssh.tunnel_options(target), '-o', 'UpdateHostKeys=no',
                   '-o', 'ClearAllForwardings=yes', *ssh.SSH[1:], command])


async def cloud_stream(ws):
    await ws.accept()
    owner = ws.app.state.server.session
    peer = owner.conn
    if peer is None or not peer.is_connected:
        return await ws.close(code=1008, reason='请先连接 AS2')
    try:
        target = await preview_target(peer, ws.app.state.server.server_port)
    except ValueError as exc:
        return await ws.close(code=1008, reason=str(exc))
    process = None
    try:
        while True:
            with anyio.fail_after(10):
                if await ws.receive_text() != 'next':
                    return await ws.close(code=1008)
            if owner.conn is not peer or not peer.is_connected:
                return await ws.close(code=1000)
            if process is None:
                process = open_reader(target)
                lines = read_lines(process.stdout)
            send_line(process, 'next')
            while True:
                line = await anyio.to_thread.run_sync(lines.get, True, 8)
                if line is None:
                    raise ConnectionError()
                if line.startswith(b'XYZ '):
                    break
            if owner.conn is not peer or not peer.is_connected:
                return await ws.close(code=1000)
            await ws.send_text(line[4:].strip().decode('ascii'))
            await anyio.sleep(.2)
    except WebSocketDisconnect:
        pass
    except (OSError, Empty, TimeoutError):
        await ws.close(code=1011, reason='雷达预览中断，请检查 Orin 连接')
    finally:
        if process is not None:
            with anyio.CancelScope(shield=True):
                await anyio.to_thread.run_sync(stop_worker, process, .5)
