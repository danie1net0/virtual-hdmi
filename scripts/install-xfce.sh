#!/usr/bin/env bash
#
# install-xfce.sh
# Installs a light session (XFCE on X11 + LightDM, with auto-login) next to
# GNOME, for the monitorless machine. GNOME stays installed: only the login
# manager changes from GDM to LightDM. This script restarts nothing.
# Debian and Ubuntu only: it installs the packages with apt-get.
#
# Usage (on the machine, in the project folder):
#   sudo bash scripts/install-xfce.sh [user]           # default: the GDM auto-login user
#     (from /etc/gdm3/daemon.conf on Debian, /etc/gdm3/custom.conf on Ubuntu, where auto-login.sh
#     writes it), when AutomaticLoginEnable is true there
#
# ROOT=/folder writes the files under /folder instead of / (used by the tests).
#
# To go back to GNOME with GDM, pick gdm3 in the question dpkg-reconfigure asks: it writes
# /etc/X11/default-display-manager and points display-manager.service to gdm3.service again, the
# two this script gave to LightDM (systemctl enable alone sets neither):
#   sudo dpkg-reconfigure gdm3 && sudo reboot

set -euo pipefail

[[ "$(id -u)" -eq 0 ]] || { echo "Run with sudo." >&2; exit 1; }

ROOT="${ROOT:-}"

# The GDM configuration, as auto-login.sh picks it: Debian's gdm3 reads daemon.conf (when it is a
# file), Ubuntu's custom.conf
gdm_configuration() (
    folder="$ROOT/etc/gdm3"
    [[ -f "$folder/daemon.conf" ]] || { echo "$folder/custom.conf"; return; }
    echo "$folder/daemon.conf"
)

# The user GDM logs in automatically: the last AutomaticLogin=, when the last AutomaticLoginEnable=
# is true (GDM takes it in any case, or 1). GNOME Settings, turning the login off, writes
# AutomaticLoginEnable=False and keeps AutomaticLogin=. Nothing with no configuration.
autologin_user() (
    file="$(gdm_configuration)"
    awk -F '[[:space:]]*=[[:space:]]*' '
        $1 == "AutomaticLoginEnable" { enabled = tolower($2) == "true" || $2 == "1" }
        $1 == "AutomaticLogin" { user = $2 }
        END { if (enabled) { print user } }
    ' "$file" 2>/dev/null || true
)

USER_NAME="${1:-$(autologin_user)}"
[[ -n "$USER_NAME" ]] || { echo "Give the user: sudo bash scripts/install-xfce.sh <user>" >&2; exit 1; }
# The user names auto-login.sh takes, for the same reasons: none starting with -, which id would read
# as an option, none of digits alone, which id would take for a user number (LightDM would then log
# in nobody), not . or .., and no character that would change the autologin-user= value
[[ "$USER_NAME" =~ ^[A-Za-z0-9_.][A-Za-z0-9_.@-]*$ ]] || { echo "Invalid user name: $USER_NAME (letters, digits, _, ., - and @, not starting with - or @)." >&2; exit 1; }
[[ ! "$USER_NAME" =~ ^([0-9]+|[.][.]?)$ ]] || { echo "Invalid user name: $USER_NAME (all digits, . and .. are no user names)." >&2; exit 1; }
id -- "$USER_NAME" >/dev/null 2>&1 || { echo "User $USER_NAME does not exist." >&2; exit 1; }

echo "==> Installing XFCE, LightDM and the X server"
export DEBIAN_FRONTEND=noninteractive
echo "lightdm shared/default-x-display-manager select lightdm" | debconf-set-selections
apt-get update
apt-get install -y --no-install-recommends \
    xfce4 xfce4-terminal xfce4-settings lightdm lightdm-gtk-greeter \
    xserver-xorg xserver-xorg-core x11-xserver-utils dbus-x11

# Polkit agent: pkexec from the Install EDID button needs one to ask for the password.
# Installs the first one the distribution offers. apt-cache runs in the C locale: sudo on Debian and
# Ubuntu loads /etc/default/locale, and a translated policy has no "Candidate:" (pt_BR: "Candidato:").
install_polkit_agent() (
    for package in policykit-1-gnome polkit-gnome lxpolkit mate-polkit; do
        if LC_ALL=C apt-cache policy "$package" 2>/dev/null | grep -q 'Candidate: *[^( ]'; then
            apt-get install -y --no-install-recommends "$package"
            echo "    polkit agent: $package"
            return
        fi
    done

    echo "    Warning: no polkit agent available; the Install EDID button will not ask for the password." >&2
)

install_polkit_agent

echo "==> Auto-login of $USER_NAME in the XFCE session"
mkdir -p "$ROOT/etc/lightdm/lightdm.conf.d" "$ROOT/etc/X11"
cat > "$ROOT/etc/lightdm/lightdm.conf.d/50-autologin-xfce.conf" <<EOF
[Seat:*]
autologin-user=$USER_NAME
autologin-user-timeout=0
autologin-session=xfce
user-session=xfce
EOF

echo "==> LightDM as the login manager"
echo /usr/sbin/lightdm > "$ROOT/etc/X11/default-display-manager"
systemctl enable --force lightdm.service

echo
echo "Done. Reboot with: sudo reboot"
echo "After boot: python3 virtual-monitor.py --list    (should show X11 (xrandr))"
echo "To go back to GNOME: sudo dpkg-reconfigure gdm3 (pick gdm3) && sudo reboot"
