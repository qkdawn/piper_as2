#!/usr/bin/env bash
# Run from ~/as2_platform/bridge. Switch only our own user service.
set -Eeu -o pipefail
umask 077
exec 9>deploy.lock
flock -n 9
unit=as2-bridge.service
link="$HOME/.config/systemd/user/$unit"
target="$PWD/current/$unit"
[[ "$1" =~ ^releases/[0-9a-f]{12}$ && -x "$1/zenoh-bridge-dds" ]]
[[ ! -e current || -L current ]]
[[ ! -e previous || -L previous ]]
[[ ! -e "$link" && ! -L "$link" || "$(readlink "$link")" == "$target" ]]
old=$(readlink current || true)
if [[ -z "$old" ]]; then
    [[ -z "$(systemctl --user show "$unit" -p FragmentPath --value)" ]]
    python3 -B -c 'import socket; socket.socket().bind(("127.0.0.1",7447))'
fi
swap() {
    ln -s "$1" "$2.$$"
    mv -Tf "$2.$$" "$2"
}
reload() {
    systemctl --user daemon-reload
    systemctl --user restart "$unit"
}
restore() {
    trap - ERR
    if [[ -n "$old" ]]; then
        swap "$old" current
        reload
    else
        systemctl --user disable --now "$unit" || true
        if [[ "$(readlink "$link")" == "$target" ]]; then unlink "$link"; fi
        unlink current
        systemctl --user daemon-reload
    fi
    exit 1
}
mkdir -p "$(dirname "$link")"
swap "$1" current
trap restore ERR
if [[ ! -L "$link" ]]; then ln -s "$target" "$link"; fi
reload
sleep 3
systemctl --user is-active --quiet "$unit"
python3 -B -c 'import socket; socket.create_connection(("127.0.0.1",7447),2).close()'
systemctl --user enable "$unit"
if [[ -n "$old" ]]; then swap "$old" previous; fi
trap - ERR
echo "Active $1"
loginctl show-user "$(id -un)" -p Linger || true
