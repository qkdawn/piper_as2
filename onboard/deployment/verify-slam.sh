#!/usr/bin/env bash
set -euo pipefail
export LC_ALL=C
profile=$(nmcli -g GENERAL.CON-UUID device show eth0)
[[ $(nmcli -g GENERAL.STATE device show eth0) == 100* ]]
[[ $(nmcli -g connection.autoconnect connection show uuid "$profile") == yes ]]
[[ $(nmcli -g ipv4.method connection show uuid "$profile") == manual ]]
[[ $(nmcli -g ipv4.never-default connection show uuid "$profile") == yes ]]
[[ $(nmcli -g ipv4.addresses connection show uuid "$profile") == 192.168.123.18/24 ]]
ip -4 addr show dev eth0 | grep -F 'inet 192.168.123.18/24 '
if [[ ${1:-} == network ]]; then exit 0; fi
unit=as2-onboard.service
systemctl is-enabled --quiet "$unit"
systemctl is-active --quiet "$unit"
prop() { systemctl show "$unit" --property="$1" --value; }
[[ $(prop User) == unitree && $(prop Type) == notify && $(prop WatchdogUSec) != 0 ]]
pid=$(prop MainPID)
[[ $pid -gt 1 ]]
release=$(readlink -f "$HOME/as2_platform/onboard-current")
grep -Fq "$release/slam.py" "/proc/$pid/cmdline"
last=$(prop WatchdogTimestampMonotonic)
for i in {1..5}; do
    sleep 8
    systemctl is-active --quiet "$unit"
    now=$(prop WatchdogTimestampMonotonic)
    [[ $(prop MainPID) == "$pid" && $now -gt $last ]]
    last=$now
done
echo "Healthy $release pid=$pid boot=$(cat /proc/sys/kernel/random/boot_id)"
