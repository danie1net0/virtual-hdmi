#!/usr/bin/env bash
#
# auto-login.sh
# Turns automatic login on (or off) in the display manager, so a machine with no monitor opens the
# desktop session at boot: the remote desktop server, the virtual monitor and virtual-monitor over
# SSH all need that session. Usually run by the app: virtual-monitor --auto-login [on|off].
#
# Finds the display manager from display-manager.service (openSUSE's display-manager-legacy.service,
# display-manager.service itself on Leap 15, starts the one update-alternatives chose): GDM
# (/etc/gdm3/daemon.conf on Debian, /etc/gdm3/custom.conf on Ubuntu, /etc/gdm/custom.conf
# elsewhere), SDDM, LightDM or greetd (/etc/greetd/config.toml; COSMIC's cosmic-greeter,
# /etc/greetd/cosmic-greeter.toml). SDDM and
# LightDM get a drop-in file, and the user to log in leaves their main file (/etc/sddm.conf,
# /etc/lightdm/lightdm.conf, where raspi-config writes it) and their other drop-ins (where KDE's
# System Settings writes it; LightDM's in /etc/xdg/lightdm/lightdm.conf.d too), on or off; a
# session chosen there stays, and the drop-in then sets none, but an empty one goes, since it would
# win over ours and log in to no session. A session the distribution's packages choose in
# /usr/lib/sddm/sddm.conf.d or /usr/share/lightdm/lightdm.conf.d, read first, counts too; those
# files stay as they are. Where LightDM's PAM service lets only the autologin group
# log in automatically (Arch), the group is created when missing and the user joins it. greetd
# starts no X server, so it gets COSMIC or the first Wayland session, and an X11 session is
# refused. For greetd it also marks the session as graphical in greetd's PAM service, before its
# first session line, which remote desktop servers need.
# openSUSE's GDM, SDDM and LightDM read DISPLAYMANAGER_AUTOLOGIN in /etc/sysconfig/displaymanager
# over their own files, so it gets the user too, or nothing when off.
# Keeps a *.before-auto-login copy of every file it edits, and writes a file that is a symbolic link
# through the link, which stays. SDDM reads every file of
# /etc/sddm.conf.d, not only *.conf ones, so the copies of its drop-ins go to
# /etc/sddm.conf.d.before-auto-login, under the drop-in's name.
#
# Usage:
#   sudo bash scripts/auto-login.sh USER [on|off]
#
# ROOT=/folder reads and writes the files under /folder instead of / (used by the tests).

set -euo pipefail

fail() {
    echo "$1" >&2
    exit 1
}

[[ "$(id -u)" -eq 0 ]] || fail "Run with sudo."

ROOT="${ROOT:-}"
USER_NAME="${1:-}"
STATE="${2:-on}"
WAYLAND_SESSIONS="$ROOT/usr/share/wayland-sessions"
SESSION_FOLDERS=("$WAYLAND_SESSIONS" "$ROOT/usr/share/xsessions")
SDDM_DROP_INS="$ROOT/etc/sddm.conf.d"
SDDM_COPIES="$SDDM_DROP_INS.before-auto-login"

[[ -n "$USER_NAME" ]] || fail "Give the user: sudo bash scripts/auto-login.sh <user> [on|off]"
# The names useradd takes (shadow's chkname), but none ending in $: letters, digits, _, . and -, not
# starting with -, which gpasswd would read as an option. Then @ too, after the first character: the
# names of SSSD, FreeIPA and Active Directory users (jdoe@corp.example.com), which id resolves and the
# app passes as the login name; @ changes none of the INI, TOML and awk values nor the gpasswd
# argument. Not all digits either, which id would read as a user number, and not the folder names .
# and ... No space, quote, \, #, ; or other character that would change the INI, TOML and awk values
# the user goes into as it is.
[[ "$USER_NAME" =~ ^[A-Za-z0-9_.][A-Za-z0-9_.@-]*$ ]] || fail "Invalid user name: $USER_NAME (letters, digits, _, ., - and @, not starting with - or @)."
[[ ! "$USER_NAME" =~ ^([0-9]+|[.][.]?)$ ]] || fail "Invalid user name: $USER_NAME (all digits, . and .. are no user names)."
[[ "$STATE" == on || "$STATE" == off ]] || fail "Use on or off, not $STATE."
id "$USER_NAME" >/dev/null 2>&1 || fail "User $USER_NAME does not exist."

# Replaces FILE with CONTENT through a copy in the same folder, so that a power cut or a full disk
# leaves the old file or the new one, never half of one; the copy keeps the owner and permissions.
# The copy is hidden (.NAME.virtual-monitor-new): SDDM reads every file of its folder but hidden
# ones, so a run cut before the move leaves nothing it reads. A FILE that is a symbolic link stays
# one: the file it leads to is the one replaced (a lightdm.conf linked to a vendor file).
replace_file() (
    file="$(link_target "$1")"
    new="$(dirname "$file")/.$(basename "$file").virtual-monitor-new"
    cp -p "$file" "$new"
    printf '%s\n' "$2" > "$new"
    mv -f "$new" "$file"
)

# FILE, or the file its symbolic links lead to
link_target() (
    file="$1"
    while [[ -L "$file" ]]; do
        file="$(linked_file "$file")"
    done

    echo "$file"
)

# The file the symbolic link LINK points to, a relative target being relative to the link's folder
# (macOS's readlink, where the tests also run, has no -f to follow them all)
linked_file() (
    target="$(readlink "$1")"
    [[ "$target" != /* ]] || { echo "$target"; return; }
    echo "$(dirname "$1")/$target"
)

# Where the copy of FILE goes: FILE.before-auto-login, next to it, but an SDDM drop-in's goes to
# SDDM_COPIES, since SDDM reads every file of its folder and a copy there would log in the user it
# keeps
copy_of() (
    [[ "$(dirname "$1")" == "$SDDM_DROP_INS" ]] || { echo "$1.before-auto-login"; return; }
    echo "$SDDM_COPIES/$(basename "$1")"
)

# Copies FILE, when it exists, unless an earlier run already did: the copy keeps the original
backup() (
    file="$1"
    copy="$(copy_of "$file")"
    [[ -e "$file" && ! -e "$copy" ]] || return 0
    mkdir -p "$(dirname "$copy")"
    cp "$file" "$copy"
)

# Name of the unit display-manager.service points to (gdm3, sddm, lightdm, greetd...), or nothing.
# openSUSE Leap 15 has no link: its xdm package ships display-manager.service itself, the unit
# Tumbleweed renamed display-manager-legacy.service; a link to another unit wins over it.
display_manager_unit() (
    unit="$(basename "$(readlink "$ROOT/etc/systemd/system/display-manager.service")" .service)"
    [[ -n "$unit" || ! -e "$ROOT/usr/lib/systemd/system/display-manager.service" ]] || unit=display-manager-legacy
    echo "$unit"
)

# The display manager: the unit's name, but openSUSE's display-manager-legacy.service runs
# /usr/lib/X11/display-manager, which starts the one update-alternatives chose (the link
# /etc/alternatives/default-displaymanager to /usr/lib/X11/displaymanagers/NAME: gdm, sddm,
# lightdm, xdm, console...); with no choice, the unit's name
display_manager() (
    unit="$(display_manager_unit)"
    [[ "$unit" == display-manager-legacy ]] || { echo "$unit"; return; }
    chosen="$(basename "$(readlink "$ROOT/etc/alternatives/default-displaymanager")")"
    echo "${chosen:-$unit}"
)

# The first desktop session installed in the FOLDERS, in their order
session_file() (
    for folder in "$@"; do
        for file in "$folder"/*.desktop; do
            [[ -f "$file" ]] || continue
            echo "$file"
            return
        done
    done
)

# The name of the first desktop session installed, Wayland before X11
session_name() (
    file="$(session_file "${SESSION_FOLDERS[@]}")"
    basename "$file" .desktop
)

# Debian and Ubuntu's GDM reads /etc/gdm3 whatever the unit display-manager.service points to
# (gdm3.service is an alias of gdm.service there), GDM elsewhere /etc/gdm. Debian's gdm3 reads
# daemon.conf; Ubuntu's, and GDM elsewhere, custom.conf.
gdm_configuration() (
    folder="$ROOT/etc/gdm3"
    [[ -e "$folder" ]] || folder="$ROOT/etc/gdm"
    [[ -f "$folder/daemon.conf" ]] || { echo "$folder/custom.conf"; return; }
    echo "$folder/daemon.conf"
)

configure_gdm() (
    file="$(gdm_configuration)"
    mkdir -p "$(dirname "$file")"
    backup "$file"
    : >> "$file"

    # The settings go under [daemon], which comes at the end when the file has none
    content="$(awk -v state="$STATE" -v user="$USER_NAME" '
        function settings() { if (state == "on") { print "AutomaticLoginEnable=true"; print "AutomaticLogin=" user } }
        /^[[:space:]]*AutomaticLogin(Enable)?[[:space:]]*=/ { next }
        { print }
        /^\[daemon\]/ { daemon++; settings() }
        END { if (!daemon) { print "[daemon]"; settings() } }
    ' "$file")"
    replace_file "$file" "$content"
    echo "    $file"
)

# SDDM and LightDM read their main file after the drop-in folder (SDDM every file of the folder,
# LightDM only *.conf ones, both in the order of their names), so the user to log in set there
# (raspi-config writes autologin-user= in lightdm.conf) wins over the drop-in; another drop-in
# (KDE's System Settings writes kde_settings.conf) logs that user in even when ours is gone. The
# keys that match the extended regular expression KEY, in the sections whose header starts with
# SECTION, go from FILE (SECTION KEY FILE); a file without them stays untouched. A session set
# there stays: it is the user's choice. An empty one goes: read after ours, it would leave the
# display manager with no session to log in to.
drop_user_keys() (
    [[ -f "$3" ]] || return 0
    grep -qE "$2" "$3" || return 0
    backup "$3"
    content="$(awk -v wanted="$1" -v key="$2" '
        /^\[/ { section = $0 }
        index(section, wanted) == 1 && $0 ~ key { next }
        { print }
    ' "$3")"
    replace_file "$3" "$content"
    echo "    $3"
)

# The user to log in leaves the FILES the display manager reads, its drop-ins and its main file
# (SECTION KEY FILES..., see drop_user_keys); a name that is no file is skipped, and ours is gone
# by then
drop_user_everywhere() (
    for file in "${@:3}"; do
        drop_user_keys "$1" "$2" "$file"
    done
)

# The lines of the FILES that match the extended regular expression KEY in the sections whose
# header starts with SECTION (SECTION KEY FILES...). The shell opens the file, since it refuses a
# folder, which some versions of awk read as an empty file.
lines_setting() (
    for file in "${@:3}"; do
        [[ -f "$file" ]] || continue
        awk -v wanted="$1" -v key="$2" '/^\[/ { section = $0 } index(section, wanted) == 1 && $0 ~ key' < "$file"
    done
)

# The session for our drop-in to set (SECTION KEY FILES..., see lines_setting): the first one
# installed, or none when the other drop-ins or the main file choose one. Ours sorts after the
# drop-ins the user has, so its session would win over the one they chose.
drop_in_session() (
    chosen="$(lines_setting "$@")"
    [[ -z "$chosen" ]] || return 0
    session_name
)

# A key set to something, and one left empty (KDE's System Settings leaves Session= empty when
# off, and so do some distributions' sddm.conf). Both SDDM and LightDM take an empty value as the
# session to log in to, find none of that name and log in nobody.
SET='[[:space:]]*=[[:space:]]*[^[:space:]]'
EMPTY='[[:space:]]*=[[:space:]]*$'

configure_sddm() (
    file="$SDDM_DROP_INS/virtual-monitor-autologin.conf"
    rm -f "$file"
    # SDDM reads every file of the folder, whatever its name ends in, then sddm.conf
    files=("$SDDM_DROP_INS"/* "$ROOT/etc/sddm.conf")
    drop_user_everywhere "[Autologin]" "^[[:space:]]*(User[[:space:]]*=|Session$EMPTY)" "${files[@]}"
    [[ "$STATE" == on ]] || return 0

    # Before them, SDDM reads the drop-ins the packages ship, whose session is a choice too
    session="$(drop_in_session "[Autologin]" "^[[:space:]]*Session$SET" "$ROOT/usr/lib/sddm/sddm.conf.d"/* "${files[@]}")"
    mkdir -p "$SDDM_DROP_INS"
    printf '[Autologin]\nUser=%s\n' "$USER_NAME" > "$file"
    [[ -z "$session" ]] || echo "Session=$session" >> "$file"
    echo "    $file"
)

has_autologin_group() {
    grep -q '^autologin:' "$ROOT/etc/group" 2>/dev/null
}

# Arch's LightDM lets only members of the autologin group log in automatically (pam_succeed_if
# "user ingroup autologin" in its PAM service) and leaves creating the group to the user
create_autologin_group() {
    grep -qE '^[^#]*[[:space:]]ingroup[[:space:]]+autologin([[:space:]]|$)' "$ROOT/etc/pam.d/lightdm-autologin" 2>/dev/null || return 0
    has_autologin_group || groupadd -r autologin
}

# Some distributions only let members of the autologin group log in automatically
join_autologin_group() {
    create_autologin_group
    has_autologin_group || return 0
    gpasswd -a "$USER_NAME" autologin
}

configure_lightdm() (
    folder="$ROOT/etc/lightdm/lightdm.conf.d"
    file="$folder/60-virtual-monitor-autologin.conf"
    rm -f "$file"
    # LightDM reads the *.conf drop-ins the packages ship in /usr/share/lightdm/lightdm.conf.d (left
    # as they are), those of /etc/xdg/lightdm/lightdm.conf.d, then those of
    # /etc/lightdm/lightdm.conf.d, then lightdm.conf. autologin-user-timeout= is no user: it stays.
    files=("$ROOT/etc/xdg/lightdm/lightdm.conf.d"/*.conf "$folder"/*.conf "$ROOT/etc/lightdm/lightdm.conf")
    # [Seat:*], [Seat:seat0] and the old [SeatDefaults]
    drop_user_everywhere "[Seat" "^[[:space:]]*(autologin-user[[:space:]]*=|autologin-session$EMPTY)" "${files[@]}"
    [[ "$STATE" == on ]] || return 0

    # Without autologin-session, LightDM logs in to the user-session, which is a choice too
    session="$(drop_in_session "[Seat" "^[[:space:]]*(autologin-session|user-session)$SET" "$ROOT/usr/share/lightdm/lightdm.conf.d"/*.conf "${files[@]}")"
    mkdir -p "$folder"
    printf '[Seat:*]\nautologin-user=%s\nautologin-user-timeout=0\n' "$USER_NAME" > "$file"
    [[ -z "$session" ]] || echo "autologin-session=$session" >> "$file"
    join_autologin_group
    echo "    $file"
)

# openSUSE's GDM, SDDM and LightDM take the user to log in from DISPLAYMANAGER_AUTOLOGIN in
# /etc/sysconfig/displaymanager over their own files: GDM logs in nobody while it is empty, SDDM
# takes it for the user even when empty, LightDM when it is set. It gets the user, or nothing when
# off, in place of its first line (the one the display managers read; the others go), or at the end.
SYSCONFIG="$ROOT/etc/sysconfig/displaymanager"

configure_sysconfig() (
    [[ -f "$SYSCONFIG" ]] || return 0
    user="$USER_NAME"
    [[ "$STATE" == on ]] || user=""
    backup "$SYSCONFIG"
    content="$(awk -v line="DISPLAYMANAGER_AUTOLOGIN=\"$user\"" '
        /^[[:space:]]*DISPLAYMANAGER_AUTOLOGIN[[:space:]]*=/ { if (!set++) print line; next }
        { print }
        END { if (!set) print line }
    ' "$SYSCONFIG")"
    replace_file "$SYSCONFIG" "$content"
    echo "    $SYSCONFIG"
)

# The file the display manager reads: cosmic-greeter.service runs greetd with cosmic-greeter.toml,
# greetd.service reads config.toml
greetd_configuration() (
    [[ "$MANAGER" == cosmic-greeter ]] || { echo "$ROOT/etc/greetd/config.toml"; return; }
    echo "$ROOT/etc/greetd/cosmic-greeter.toml"
)

# The command greetd runs for the automatic session: COSMIC's, else the Exec line of the first
# Wayland session. greetd starts no X server, and an X11 session's command needs one.
greetd_command() (
    if command -v start-cosmic >/dev/null; then
        echo start-cosmic
        return
    fi

    # With no session file, sed reads nothing and the command is empty
    file="$(session_file "$WAYLAND_SESSIONS")"
    sed -n 's/^Exec=//p' "${file:-/dev/null}" | head -n 1
)

# TEXT inside a TOML string: a backslash or a double quote gets a backslash before it
toml_text() (
    printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g'
)

# A [general] setting of greetd's configuration (FILE KEY DEFAULT): service is the PAM service it
# logs in with, runfile the file that makes it skip [initial_session] when it starts again. TOML
# strings take double quotes or single ones.
greetd_setting() (
    value="$(awk -F "[\"']" -v key="$2" '/^\[/ { general = ($0 ~ /^\[general\]/) } general && $1 ~ "^[[:space:]]*" key "[[:space:]]*=" { print $2; exit }' "$1")"
    echo "${value:-$3}"
)

# greetd starts [initial_session] without saying it is graphical, so logind records it as a tty
# session and remote desktop servers (Jump Desktop Connect, for one) find no graphical session.
# A pam_env line in greetd's PAM service sets XDG_SESSION_TYPE before pam_systemd reads it: wayland,
# since greetd starts COSMIC or a Wayland session.
SESSION_TYPE_FILE="/etc/security/virtual-monitor-session.conf"
PAM_LINE="session optional pam_env.so readenv=0 conffile=$SESSION_TYPE_FILE"

configure_session_type() (
    pam="$ROOT/etc/pam.d/$1"
    [[ -f "$pam" ]] || { echo "    no $pam: the session type stays as greetd sets it"; return 0; }
    backup "$pam"

    # The line goes before the first session line (-session too) or @include (Debian's greetd
    # service starts with @include login), so that pam_systemd, later, sees the type; with neither,
    # at the end
    content="$(awk -v line="$PAM_LINE" -v state="$STATE" '
        index($0, "virtual-monitor-session.conf") { next }
        state == "on" && !added && /^[[:space:]]*(-?session|@include)[[:space:]]/ { print line; added++ }
        { print }
        END { if (state == "on" && !added) { print line } }
    ' "$pam")"
    replace_file "$pam" "$content"
    echo "    $pam"

    rm -f "$ROOT$SESSION_TYPE_FILE"
    [[ "$STATE" == on ]] || return 0
    mkdir -p "$(dirname "$ROOT$SESSION_TYPE_FILE")"
    echo "XDG_SESSION_TYPE OVERRIDE=wayland" > "$ROOT$SESSION_TYPE_FILE"
    echo "    $ROOT$SESSION_TYPE_FILE"
)

# The [initial_session] table, after a blank line, that logs the user in; nothing when turning it off
initial_session() (
    [[ "$STATE" == on ]] || return 0
    command="$(greetd_command)"
    [[ -n "$command" ]] || fail "No Wayland session found for greetd to start: greetd starts no X server, so it cannot open an X11 session (LightDM, SDDM and GDM can)."
    printf '\n\n[initial_session]\ncommand = "%s"\nuser = "%s"' "$(toml_text "$command")" "$USER_NAME"
)

configure_greetd() (
    file="$(greetd_configuration)"
    [[ -f "$file" ]] || fail "greetd has no configuration: no $file."
    session="$(initial_session)"
    backup "$file"

    # The [initial_session] table is the automatic login; drop the old one before adding the new
    content="$(awk '/^\[/ { skip = ($0 ~ /^\[initial_session\]/) } !skip' "$file")"
    replace_file "$file" "$content$session"
    echo "    $file"

    configure_session_type "$(greetd_setting "$file" service greetd)"
)

# greetd runs [initial_session] once per boot: restarting it opens the session only without the runfile
greetd_reopen() (
    file="$(greetd_configuration)"
    echo "sudo rm -f $(greetd_setting "$file" runfile /run/greetd.run) && $REOPEN"
)

# The command that opens the session again after logging out
REOPEN="sudo systemctl restart display-manager"
MANAGER="$(display_manager)"
echo "==> Automatic login of $USER_NAME: $STATE (${MANAGER:-no display manager})"
case "$MANAGER" in
    gdm3 | gdm) configure_gdm; configure_sysconfig ;;
    sddm) configure_sddm; configure_sysconfig ;;
    lightdm) configure_lightdm; configure_sysconfig ;;
    greetd | cosmic-greeter) configure_greetd; REOPEN="$(greetd_reopen)" ;;
    *) fail "Unknown display manager (${MANAGER:-none}): turn automatic login on in its settings." ;;
esac

echo
echo "Done. It takes effect at the next boot: sudo reboot"
[[ "$STATE" == on ]] || exit 0
echo "Anyone at the machine now gets the desktop without a password; remote access keeps its own."
echo "Logging out ends the session until the next boot; to open it again: $REOPEN"
