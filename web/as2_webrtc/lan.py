"""Per-session ICE candidate selection for the local AS2 control page."""

from ipaddress import IPv4Address
import re
import socket

from aiortc.sdp import candidate_from_sdp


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
    # Keep browser-specific SDP extensions and the original line endings.
    return "".join(_prefer_media(part, address) for part in re.split(r"(?m)(?=^m=)", sdp))


def _prefer_media(section, address):
    lines = section.splitlines(keepends=True)
    try:
        candidates = {line: candidate_from_sdp(line.removeprefix("a=candidate:"))
                      for line in lines if line.startswith("a=candidate:")}
    except (ValueError, AssertionError):
        return section
    selected = {line: c for line, c in candidates.items() if c.ip == address and c.protocol.lower() == "udp"}
    # Never strand a component, e.g. an unbundled RTCP transport.
    if not selected or {c.component for c in candidates.values()} != {c.component for c in selected.values()}:
        return section
    primary = next((c for c in selected.values() if c.component == 1), None)
    result = "".join(line for line in lines if line not in candidates or line in selected)
    if not primary:
        return result
    # Preserve inactive and trickle-ICE placeholders, and every unknown attribute.
    result = re.sub(r"(?m)^c=IN IP[46] (?!0\.0\.0\.0\s|::\s)\S+", f"c=IN IP4 {address}", result)
    return re.sub(r"(?m)^(m=\S+ )(?![09] )\d+(?= )", rf"\g<1>{primary.port}", result)
