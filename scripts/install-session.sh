#!/usr/bin/env bash
#
# install-session.sh
# Installs keep-session.sh as a systemd service, so the auto-login session
# becomes the active one again if GDM opens the login screen on top of it.
#
# Usage (on the machine, in the project folder):
#   sudo bash scripts/install-session.sh
#
# ROOT=/folder writes the files under /folder instead of / (used by the tests).
#
# To undo:
#   sudo systemctl disable --now keep-session.service
#   sudo rm /etc/systemd/system/keep-session.service /usr/local/sbin/keep-session.sh

set -euo pipefail

[[ "$(id -u)" -eq 0 ]] || { echo "Run with sudo." >&2; exit 1; }

# The folder of the script that runs, with links resolved as the kernel did to open it: cd -P
# resolves each link before the .. after it, where a plain cd drops "link/.." from the text first and
# lands elsewhere. CDPATH= keeps cd quiet: with an exported CDPATH it prints the folder, which pwd
# prints again.
SCRIPT_FOLDER="$(CDPATH= cd -P -- "$(dirname "$0")" && pwd)"
ROOT="${ROOT:-}"
SCRIPT="/usr/local/sbin/keep-session.sh"
SERVICE="$ROOT/etc/systemd/system/keep-session.service"

echo "==> Installing $SCRIPT"
mkdir -p "$ROOT/usr/local/sbin" "$(dirname "$SERVICE")"
install -m 755 "$SCRIPT_FOLDER/keep-session.sh" "$ROOT$SCRIPT"

echo "==> Creating the keep-session.service service"
# After= without Wants=: the service waits for GDM but does not start it, so a machine that
# install-xfce.sh moved to LightDM gets no second display manager on seat0
cat > "$SERVICE" <<EOF
[Unit]
Description=Keeps the GDM auto-login session active
After=gdm.service

[Service]
Type=simple
ExecStart=$SCRIPT

[Install]
WantedBy=graphical.target
EOF

systemctl daemon-reload
systemctl enable keep-session.service
echo
echo "Done. The service runs during the first 5 minutes of each boot."
echo "Log: journalctl -u keep-session"
