"""Shared allowlist for the offline launcher and ROS process supervisor."""
import sys


def profiles(lyrical):
    interfaces = ('<Transport>udp6</Transport><Interfaces><NetworkInterface name="lo"/></Interfaces>'
                  if lyrical else "")
    peer = "::1" if lyrical else "127.0.0.1"
    replay = ('<Internal><HeartbeatInterval minsched="5 ms" max="10 ms">10 ms</HeartbeatInterval>'
              '<NackDelay>1 ms</NackDelay><AutoReschedNackDelay>5 ms</AutoReschedNackDelay>'
              '<BurstSize><MaxRexmit>128 KiB</MaxRexmit></BurstSize></Internal>'
              if lyrical else "")
    prefix = (f'<CycloneDDS><Domain><General>{interfaces}<AllowMulticast>false</AllowMulticast></General>'
              f'<Discovery><ParticipantIndex>auto</ParticipantIndex><Peers><Peer Address="{peer}"/>'
              '</Peers></Discovery>')
    # One JT128 sample exceeds the loopback receive buffer. Keep bursts
    # small and request missing fragments before the next 100 ms tick.
    fragments = '<FragmentSize>2 KiB</FragmentSize><MaxMessageSize>2560 B</MaxMessageSize>'
    fast = prefix.replace('</General>', fragments+'</General>') if lyrical else prefix
    end = "</Domain></CycloneDDS>"
    return prefix+end, fast+replay+end


if __name__ == "__main__":
    replay = sys.argv[1] in ("mission", "nav-bench", "check-patrol", "check-manipulation")
    print(profiles(True)[replay])
