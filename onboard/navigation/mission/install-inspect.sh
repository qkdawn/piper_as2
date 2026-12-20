#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
root="$HOME/as2_platform"
units="$HOME/.config/systemd/user"
test -r "$root/navigation-current/lyrical-env.sh"
mkdir -p "$units"
install -m 644 inspect_nav.py "$root/inspect_nav.py"
install -m 644 as2-inspect.service "$units/as2-inspect.service"
systemctl --user daemon-reload
systemctl --user enable as2-inspect.service
systemctl --user restart as2-inspect.service
