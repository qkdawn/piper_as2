#!/usr/bin/env bash
# User-service activation snapshots the installed unit independently of releases.
set -euo pipefail
release_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
root=$(dirname "$release_dir")
release=$(basename "$release_dir")
[[ $release =~ ^nav-[0-9a-f]{16}$ ]]
unit=as2-navigation.service
unit_dir="$HOME/.config/systemd/user"
mkdir -p "$unit_dir" "$root/logs"
exec 8>"$root/logs/navigation-release.lock"
flock -n 8
valid_release() { [[ $1 =~ ^nav-[0-9a-f]{16}$ || $1 =~ ^nav-web-[0-9a-f]{12}$ ]]; }
atomic_link() {
    local target=$1 link=$2
    ln -s "$target" "$link.new.$$"
    mv -Tf "$link.new.$$" "$link"
}
restore() {
    local snapshot=$1 previous
    (cd "$snapshot" && sha256sum -c SHA256SUMS)
    previous=$(cat "$snapshot/previous-link")
    if [[ -n $previous ]]; then
        valid_release "$previous" && test -d "$root/$previous"
        (cd "$root/$previous" && sha256sum -c "$snapshot/release.SHA256SUMS")
    fi
    systemctl --user stop "$unit" || true
    systemctl --user disable "$unit" || true
    if [[ -n $previous ]]; then
        atomic_link "$previous" "$root/navigation-current"
    elif [[ -L $root/navigation-current ]]; then
        unlink "$root/navigation-current"
    fi
    if [[ -f $snapshot/previous-unit.service ]]; then
        cp "$snapshot/previous-unit.service" "$unit_dir/$unit.restore.$$"
        mv -Tf "$unit_dir/$unit.restore.$$" "$unit_dir/$unit"
    elif [[ -e $unit_dir/$unit || -L $unit_dir/$unit ]]; then
        unlink "$unit_dir/$unit"
    fi
    systemctl --user daemon-reload
    if [[ $(cat "$snapshot/enabled") == true ]]; then systemctl --user enable "$unit"; fi
    if [[ $(cat "$snapshot/active") == true ]]; then systemctl --user start "$unit"; fi
}
if [[ ${1:-} == --rollback ]]; then
    saved=$(readlink "$root/logs/navigation-previous-snapshot")
    [[ $saved =~ ^navigation-snapshot-nav-[0-9a-f]{16}-[A-Za-z0-9]{8}$ ]]
    restore "$root/logs/$saved"
    echo 'Restored previous release and exact installed unit; no patrol task submitted'
    exit 0
fi
cd "$release_dir"
AS2_PLATFORM_ROOT="$root" bash verify-navigation.sh
previous=$(readlink "$root/navigation-current" || true)
[[ -z $previous ]] || { valid_release "$previous" && test -d "$root/$previous"; }
snapshot=$(mktemp -d "$root/logs/navigation-snapshot-$release-XXXXXXXX")
printf '%s\n' "$previous" >"$snapshot/previous-link"
if systemctl --user is-active --quiet "$unit"; then echo true; else echo false; fi >"$snapshot/active"
if systemctl --user is-enabled --quiet "$unit"; then echo true; else echo false; fi >"$snapshot/enabled"
# Copy effective installed bytes, including a regular unit edited since release.
if [[ -e $unit_dir/$unit ]]; then cp -L "$unit_dir/$unit" "$snapshot/previous-unit.service"; fi
if [[ -n $previous ]]; then
    (cd "$root/$previous" && find . -maxdepth 1 -type f -print0 | sort -z | xargs -0 -r sha256sum) >"$snapshot/release.SHA256SUMS"
else
    : >"$snapshot/release.SHA256SUMS"
fi
(cd "$snapshot" && sha256sum previous-link active enabled release.SHA256SUMS >SHA256SUMS
 if [[ -f previous-unit.service ]]; then sha256sum previous-unit.service >>SHA256SUMS; fi)
trap 'trap - ERR; restore "$snapshot"; exit 1' ERR
if [[ $(cat "$snapshot/active") == true ]]; then systemctl --user stop "$unit"; fi
atomic_link "$release" "$root/navigation-current"
atomic_link "$release_dir/$unit" "$unit_dir/$unit"
systemctl --user daemon-reload
systemctl --user enable --now "$unit"
systemctl --user is-active --quiet "$unit"
if [[ -n $previous && $previous != "$release" ]]; then atomic_link "$previous" "$root/navigation-previous"; fi
atomic_link "$(basename "$snapshot")" "$root/logs/navigation-previous-snapshot"
trap - ERR
printf 'Navigation bridge active: %s; no patrol task submitted\n' "$release"
