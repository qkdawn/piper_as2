"""Per-session ICE candidate selection for the local AS2 control page."""

from ipaddress import IPv4Address
import json
import socket
from types import SimpleNamespace

from aiortc import RTCSessionDescription
from unitree_webrtc_sdk import RobotConnection as SDKConnection


def local_address(target, source):
    if source:
        return str(IPv4Address(source))
    # Query the selected source without sending a packet or changing OS routes.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.connect((target, 9991))
        return sock.getsockname()[0]


def prefer_address(sdp, address):
    """Keep each media section intact if the requested address isn't offered."""
    if not address:
        return sdp
    sections = []
    for line in sdp.splitlines(keepends=True):
        if not sections or line.startswith("m="):
            sections.append([])
        sections[-1].append(line)
    result = []
    for lines in sections:
        candidates = [line for line in lines if line.startswith("a=candidate:")]
        matches = []
        for line in candidates:
            fields = line.split()
            if len(fields) >= 8 and fields[4] == address and fields[2].lower() == "udp":
                matches.append(line)
        # Never strand a component, e.g. an unbundled RTCP transport.
        if (not matches or any(len(c.split()) < 8 for c in candidates)
                or {c.split()[1] for c in candidates} != {c.split()[1] for c in matches}):
            result.extend(lines)
            continue
        primary = next((c.split() for c in matches if c.split()[1] == "1"), None)
        for line in lines:
            if line in candidates and line not in matches:
                continue
            if primary and line.startswith("c=IN IP") and line.split()[-1] not in ("0.0.0.0", "::"):
                line = "c=IN IP4 " + address + line[len(line.rstrip()):]
            if primary and line.startswith("m=") and len(line.split()) >= 3:
                media, port, rest = line.split(" ", 2)
                if port not in ("0", "9"):
                    line = f"{media} {primary[5]} {rest}"
            result.append(line)
    return "".join(result)


class RobotConnection(SDKConnection):
    # SDK 1.3.1 creates its driver inside _connect. Install the hook only on
    # this driver, leaving other sessions and the SDK's loop/cleanup untouched.
    prefer_control_lan = False
    control_source = None

    @property
    def _raw(self):
        return self._driver

    @_raw.setter
    def _raw(self, driver):
        self._driver = driver
        if driver is None or not self.prefer_control_lan:
            return
        exchange = driver.get_answer_from_local_peer

        async def local_answer(pc, ip):
            offer = pc.localDescription
            filtered = RTCSessionDescription(
                sdp=prefer_address(offer.sdp, self.control_source), type=offer.type)
            reply = await exchange(SimpleNamespace(localDescription=filtered), ip)
            if not reply:
                return reply
            answer = json.loads(reply)
            if answer.get("sdp") and answer["sdp"] != "reject":
                answer["sdp"] = prefer_address(answer["sdp"], ip)
            return json.dumps(answer)

        driver.get_answer_from_local_peer = local_answer
