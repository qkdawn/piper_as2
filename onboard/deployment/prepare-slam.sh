#!/usr/bin/env bash
# Only the Orin's internal link. Leave the original DHCP profile for maintenance.
set -euo pipefail
export LC_ALL=C
addr=192.168.123.18/24
name=as2-internal
[[ $(id -un) == unitree && $(uname -m) == aarch64 && -d $HOME/as2_platform ]]
exec 8>"$HOME/as2_platform/logs/acquire.lock"
flock -n 8 || { echo 'Acquisition in progress' >&2; exit 1; }
old=$(nmcli -g GENERAL.CON-UUID device show eth0)
[[ $old =~ ^[0-9a-fA-F-]{36}$ ]]
get() { nmcli -g "$1" connection show uuid "$old"; }
live() { ip -o -4 addr show dev eth0 | awk '{print $4}' | grep -Fx "$addr" >/dev/null; }
if [[ $(get connection.id) == "$name" ]]; then
    [[ $(get ipv4.method) == manual && $(get ipv4.addresses) == "$addr" ]]
    [[ $(get connection.autoconnect) == yes && $(get ipv4.never-default) == yes ]]
    live
    echo 'Static profile already active'
    exit 0
fi
[[ $(get ipv4.method) == auto && $(get connection.interface-name) == eth0 ]]
if nmcli con show id "$name" >/dev/null 2>&1; then
    echo "Profile $name already exists. Inspect before switching." >&2
    exit 1
fi
if ! live; then
    probe=(arping)
    if ! command -v arping >/dev/null; then
        busybox --list | grep -Fx arping >/dev/null || exit 1
        probe=(busybox arping)
    fi
    sudo "${probe[@]}" -D -I eth0 -c 3 -w 5 "${addr%/*}" || exit 1
fi
# Keep the switch and recovery independent of the SSH connection.
switch=$(cat <<'SWITCH'
set -euo pipefail
export LC_ALL=C
old=$1
addr=$2
[[ $(nmcli -g GENERAL.CON-UUID dev show eth0) == "$old" ]]
nmcli con add type ethernet ifname eth0 con-name as2-internal \
    connection.autoconnect no connection.autoconnect-priority 100 \
    ipv4.method manual ipv4.addresses "$addr" ipv4.never-default yes ipv6.method link-local
new=$(nmcli -g connection.uuid con show id as2-internal)
recover() {
    trap - EXIT
    nmcli con delete uuid "$new" || true
    nmcli --wait 10 con up uuid "$old" ifname eth0 || true
}
trap recover EXIT
nmcli --wait 20 con up uuid "$new" ifname eth0
[[ $(nmcli -g GENERAL.CON-UUID device show eth0) == "$new" ]]
[[ $(nmcli -g GENERAL.STATE device show eth0) == 100* ]]
ip -o -4 addr show dev eth0 | awk '{print $4}' | grep -Fx "$addr"
ip -4 route get 192.168.123.161 | grep -F 'dev eth0' >/dev/null
nmcli con modify uuid "$new" connection.autoconnect yes
nmcli con modify uuid "$old" connection.autoconnect no
trap - EXIT
SWITCH
)
# Systemd 245 persists transient command lines, so pass the script on one line.
sudo systemd-run --unit=as2-network-switch --collect --wait /bin/bash -c \
    'set -o pipefail; echo "$1" | base64 -d | /bin/bash -se -- "$2" "$3"' \
    as2-network-switch "$(printf '%s' "$switch" | base64 -w0)" "$old" "$addr"
