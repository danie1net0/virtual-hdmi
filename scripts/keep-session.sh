#!/usr/bin/env bash
#
# keep-session.sh
# Sometimes GDM 50 opens the login screen after the auto-login has already
# happened, and the user session keeps running on another VT, in the background.
# With no monitor, this leaves Jump Desktop capturing the login screen.
# This script runs as root during the first minutes after boot and, if the login
# screen is active on seat0 while the auto-login user's graphical session
# exists, gives the seat back to that session.
#
# Installed by install-session.sh as a systemd service.
# DRY_RUN=1 only shows what it would do (no root needed).
# WINDOW_SECONDS and INTERVAL change how long it checks and how often.
# ROOT=/folder reads the GDM configuration under /folder (used by the tests).
# The auto-login user is read where auto-login.sh writes it: /etc/gdm3/daemon.conf (Debian), else
# /etc/gdm3/custom.conf (Ubuntu), or /etc/gdm/custom.conf (Fedora, Arch); with AutomaticLoginEnable
# not true there, there is no auto-login and nothing to do.

set -euo pipefail

WINDOW_SECONDS="${WINDOW_SECONDS:-300}"
INTERVAL="${INTERVAL:-2}"
ROOT="${ROOT:-}"

# Prints "id class name type seat active" of each session, separated by tabs
# (the seat is empty in some sessions, and loginctl does not follow the -p order). A session that
# ends between the two loginctl calls gets empty properties: the failure of show-session, read
# through a process substitution, does not stop the script.
list_sessions() (
    for id in $(loginctl list-sessions --no-legend | awk '{print $1}'); do
        awk -F= -v id="$id" '
            { property[$1] = substr($0, length($1) + 2) }
            END { printf "%s\t%s\t%s\t%s\t%s\t%s\n", id, property["Class"], property["Name"], property["Type"], property["Seat"], property["Active"] }' \
            < <(loginctl show-session "$id" -p Class -p Name -p Type -p Seat -p Active)
    done
)

check() (
    user_name="$1"
    sessions="$(list_sessions)"
    active_greeter="$(awk -F'\t' '$2 == "greeter" && $6 == "yes" {print $1; exit}' <<<"$sessions")"
    user_session="$(awk -F'\t' -v user="$user_name" '$2 == "user" && $3 == user && ($4 == "wayland" || $4 == "x11") && $5 == "seat0" && $6 == "no" {print $1; exit}' <<<"$sessions")"
    [[ -n "$active_greeter" && -n "$user_session" ]] || return 0

    echo "Login screen ($active_greeter) active with session $user_session of $user_name in the background; reactivating the session."
    [[ "${DRY_RUN:-0}" != 1 ]] || return 0
    # The session may have ended meanwhile: the next check looks again
    loginctl activate "$user_session" || echo "Could not activate session $user_session; checking again." >&2
)

# The GDM configuration, as auto-login.sh picks it: daemon.conf when it is a file (Debian's gdm3),
# else custom.conf, in /etc/gdm3 or, with no such folder, /etc/gdm
gdm_configuration() (
    folder="$ROOT/etc/gdm3"
    [[ -e "$folder" ]] || folder="$ROOT/etc/gdm"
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

AUTOLOGIN_USER="$(autologin_user)"
[[ -n "$AUTOLOGIN_USER" ]] || { echo "Auto-login not configured in GDM; nothing to do."; exit 0; }

for ((attempt = 0; attempt < WINDOW_SECONDS / INTERVAL; attempt++)); do
    check "$AUTOLOGIN_USER"
    sleep "$INTERVAL"
done
