#!/usr/bin/env bash
# Run only inside a verified release. Retain the previous release for rollback.
set -euo pipefail
root=/home/unitree/as2_platform
release=${PWD##*/}
[[ $USER == unitree && $PWD == "$root/$release" && $release =~ ^slam-[0-9a-f]{12}$ ]]
unit=as2-onboard.service
target=/etc/systemd/system/$unit
link=$root/onboard-current
bash verify-slam.sh network
bash env.sh slam-check
systemd-analyze verify "$PWD/$unit"
exec 8>"$root/logs/acquire.lock"
flock -n 8 || { echo 'Acquisition in progress' >&2; exit 1; }
for legacy in as2-slam.service as2-bridge.service as2-task-link.service; do
    if systemctl --user is-active --quiet "$legacy" || systemctl --user is-enabled --quiet "$legacy"; then
        echo "Disable the legacy user service $legacy before migration" >&2
        exit 1
    fi
done
# A legacy deployment must be retired explicitly before the first native install.
if [[ -e $root/docker/slam-active ]]; then
    echo 'Legacy deployment still registered. Verify ownership and retire it first.' >&2
    exit 1
fi
previous=
active=false
enabled=false
if [[ -e $target ]]; then
    previous=$(readlink "$link")
    [[ $previous =~ ^slam-[0-9a-f]{12}$ && -d $root/$previous ]]
    cmp "$target" "$root/$previous/$unit"
    systemctl is-active --quiet "$unit" && active=true
    systemctl is-enabled --quiet "$unit" && enabled=true
else
    [[ ! -L $target && ! -e $link && ! -L $link ]]
    if systemctl cat "$unit" >/dev/null 2>&1; then exit 1; fi
fi
activate() {
    ln -s "$1" "$link.$release"
    mv -Tf "$link.$release" "$link"
    sudo -n install -m 0644 -o root -g root "$root/$1/$unit" "$target"
    sudo -n systemctl daemon-reload
}
rollback() {
    trap - EXIT
    sudo -n systemctl disable --now "$unit" || true
    if [[ -n $previous ]]; then
        activate "$previous"
        if $enabled; then sudo -n systemctl enable "$unit"; fi
        if $active; then sudo -n systemctl start "$unit"; fi
    else
        sudo -n rm -f "$target"
        if [[ $(readlink "$link" || true) == "$release" ]]; then unlink "$link"; fi
        sudo -n systemctl daemon-reload
    fi
    exit 1
}
trap rollback EXIT
if $active; then sudo -n systemctl stop "$unit"; fi
activate "$release"
sudo -n systemctl enable --now "$unit"
for i in {1..3}; do
    systemctl is-active --quiet "$unit"
    sleep 2
done
bash verify-slam.sh
trap - EXIT
echo "Installed $release; previous=${previous:-none}"
