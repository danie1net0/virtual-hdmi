#!/usr/bin/env bash
#
# set-edid.sh
# Gives the virtual monitor a new EDID right away, with no reboot, so the desktop offers a
# resolution the installed EDID lacks: the screen of whatever client connects. Usually run by the
# app (virtual-monitor --size, or the Other size row), which generates the EDID with the size asked
# for and the modes the virtual monitor has now.
#
# Writes the EDID to the kernel's override for the output (debugfs:
# /sys/kernel/debug/dri/N/OUTPUT/edid_override), then disconnects and reconnects the output
# (/sys/class/drm/cardN-OUTPUT/status), so the desktop reads its modes again, and checks that the
# output shows the new EDID (/sys/class/drm/cardN-OUTPUT/edid): a driver that keeps its own, as a
# virtual machine's video does, takes the override and ignores it, and then nothing is kept. The override lasts
# until the next boot, so the script keeps a copy in /var/lib/virtual-monitor and, with systemd,
# the virtual-monitor-edid service sets it again at every boot, before the login screen (in
# multi-user.target, so it also runs where no display manager starts the desktop).
#
# Needs the output set up by install-edid.sh, whose video=OUTPUT:e keeps it connected, and a
# driver with the override. NVIDIA's own modules have no override, and kernel lockdown (Secure
# Boot turns it on in some distributions) refuses to write it, though debugfs still lists it:
# there, install the modes with install-edid.sh (virtual-monitor --install-edid --modes '...') and
# reboot. Under lockdown, --reset still forgets the kept EDID, so the installed one comes back at
# the next boot.
#
# When --boot fails (the driver lost its override, as after installing NVIDIA's own modules), it
# turns the service off, so the next boots do not wait for the output before the login screen,
# and leaves the kept EDID, so that --reset still shows and undoes what is kept.
#
# Usage (from the project folder):
#   sudo bash scripts/set-edid.sh EDID OUTPUT   sets EDID on OUTPUT now and at every boot
#   sudo bash scripts/set-edid.sh --boot        sets the kept EDID again (the service runs it)
#   sudo bash scripts/set-edid.sh --reset       goes back to the installed EDID
# OUTPUT is the name after "cardN-" in /sys/class/drm, like HDMI-A-1.
#
# ROOT=/folder works under /folder instead of / (used by the tests).

set -euo pipefail

[[ "$(id -u)" -eq 0 ]] || { echo "Run with sudo." >&2; exit 1; }

ROOT="${ROOT:-}"
KEPT_FOLDER="$ROOT/var/lib/virtual-monitor"
KEPT_EDID="$KEPT_FOLDER/edid.bin"
KEPT_OUTPUT="$KEPT_FOLDER/output"
# Where the service finds the script at boot; SCRIPT_COPY is the same file under ROOT
SCRIPT_COPY_PATH="/usr/local/lib/virtual-monitor/set-edid.sh"
SCRIPT_COPY="$ROOT$SCRIPT_COPY_PATH"
SERVICE_NAME="virtual-monitor-edid.service"
SERVICE="$ROOT/etc/systemd/system/$SERVICE_NAME"
# The kernel lockdown modes, with the active one in brackets: "none [integrity] confidentiality"
LOCKDOWN="$ROOT/sys/kernel/security/lockdown"
# At boot the video driver may still be loading
BOOT_WAIT_SECONDS=30
# Long enough for the desktop to see the output gone before it comes back
DISCONNECTED_SECONDS=2
NO_OUTPUT="the outputs are the names after cardN- in /sys/class/drm"
INSTEAD="Install the modes instead and reboot: virtual-monitor --install-edid --modes '...'"
NO_OVERRIDE="its driver has no EDID override (NVIDIA's own modules, for one), or debugfs is off. $INSTEAD"
KEPT_GONE="with the kept EDID gone, the installed one comes back at the next boot."
IGNORED="its driver keeps its own EDID, as a virtual machine's video does, so no EDID gives it new sizes."
REFUSED="kernel lockdown (Secure Boot turns it on in some distributions) refuses every write to debugfs. $INSTEAD"

fail() {
    echo "$1" >&2
    exit 1
}

valid_output_name() {
    [[ "$OUTPUT" =~ ^[A-Za-z]+(-[A-Za-z]+)?-[0-9]+$ ]]
}

check_output_name() {
    valid_output_name || fail "Invalid OUTPUT: $OUTPUT (like HDMI-A-1 or DP-1)"
}

check_edid() {
    [[ -f "$1" ]] || fail "$1 not found"
    [[ "$(wc -c < "$1")" -eq 256 ]] || fail "$1 is not 256 bytes; it does not look like an EDID."
}

# The cardN-OUTPUT folder of the output; nothing, and a failure, when the machine has no such output.
# The folder is the output's only with N all digits: for A-1, the glob also finds card0-HDMI-A-1,
# whose N would be 0-HDMI
output_folder() (
    for folder in "$ROOT"/sys/class/drm/card[0-9]*-"$OUTPUT"; do
        name="${folder##*/}"
        number="${name#card}"
        number="${number%-"$OUTPUT"}"
        [[ "$number" != *[!0-9]* && -e "$folder/status" ]] && echo "$folder" && return
    done
)

# The EDID override of the output in the folder $1: debugfs numbers the GPUs like the cardN folders
override_path() (
    name="${1##*/}"
    card="${name#card}"
    echo "$ROOT/sys/kernel/debug/dri/${card%%-*}/$OUTPUT/edid_override"
)

# Sets OUTPUT_FOLDER, STATUS_FILE and OVERRIDE for OUTPUT; fails when the machine has no such output
locate_output() {
    OUTPUT_FOLDER="$(output_folder)"
    [[ -n "$OUTPUT_FOLDER" ]] || return

    STATUS_FILE="$OUTPUT_FOLDER/status"
    OVERRIDE="$(override_path "$OUTPUT_FOLDER")"
}

has_override() {
    locate_output && [[ -e "$OVERRIDE" ]]
}

# Waits until the output and its override exist, then prints ready; nothing after BOOT_WAIT_SECONDS.
# The caller then runs locate_output itself.
wait_for_output() (
    for ((attempt = 0; attempt < BOOT_WAIT_SECONDS; attempt++)); do
        has_override && { echo ready; return; }
        sleep 1
    done

    has_override || return 0
    echo ready
)

locked_down() {
    [[ -e "$LOCKDOWN" ]] && [[ "$(cat "$LOCKDOWN")" != *"[none]"* ]]
}

# Writes the EDID file $1 to the override; bash would only say "Operation not permitted" or
# "Invalid argument" when the kernel refuses it
write_override() {
    { cat "$1" > "$OVERRIDE"; } 2> /dev/null || refuse_edid
}

# Why the kernel refused the EDID: under lockdown, which leaves the override listed, it refuses
# every write; else it took the file for no EDID (256 bytes that are not one)
refuse_edid() {
    locked_down || fail "The kernel refused the EDID for $OUTPUT (is it a valid EDID?)"
    fail "The kernel refused the EDID for $OUTPUT: $REFUSED"
}

# The bytes of the file $1 as text, which bash can compare: a variable cannot hold an EDID's zero bytes
bytes_of() {
    od -An -v -tx1 "$1" 2> /dev/null
}

# The output, back from reconnect, shows the EDID file $1, as the kernel read it from the override
check_taken() {
    [[ "$(bytes_of "$OUTPUT_FOLDER/edid")" == "$(bytes_of "$1")" ]] || fail "$OUTPUT does not show the new EDID: $IGNORED"
}

# The desktop reads the modes again only when the output comes back: a hotplug event alone does not
# make every desktop look again. "on" is what video=OUTPUT:e set at boot.
reconnect() {
    echo off > "$STATUS_FILE"
    sleep "$DISCONNECTED_SECONDS"
    echo on > "$STATUS_FILE"
}

write_service() {
    mkdir -p "$(dirname "$SERVICE")"
    cat > "$SERVICE" <<EOF
[Unit]
Description=Virtual monitor EDID chosen in the app
After=systemd-modules-load.service sys-kernel-debug.mount
Before=display-manager.service

[Service]
Type=oneshot
ExecStart=/usr/bin/env bash $SCRIPT_COPY_PATH --boot

[Install]
WantedBy=multi-user.target
EOF
}

# The copy that the service runs belongs to root: a script in the user's folder could be changed
# to run anything as root at boot
# Run from that copy (sudo bash /usr/local/lib/virtual-monitor/set-edid.sh EDID OUTPUT), it is
# already there
copy_script() {
    [[ ! "$0" -ef "$SCRIPT_COPY" ]] || return 0
    mkdir -p "$(dirname "$SCRIPT_COPY")"
    install -m 755 "$0" "$SCRIPT_COPY"
}

# systemd runs the machine, as sd_booted checks: a Debian booted with sysvinit can have systemctl
# too, whose daemon-reload then fails
systemd_running() {
    command -v systemctl >/dev/null && [[ -d "$ROOT/run/systemd/system" ]]
}

install_service() {
    copy_script
    write_service
    systemctl daemon-reload
    systemctl enable --quiet "$SERVICE_NAME"
}

# Given the kept EDID itself (sudo bash set-edid.sh /var/lib/virtual-monitor/edid.bin OUTPUT), it is
# already kept: install refuses to copy a file onto itself
keep_edid() {
    [[ ! "$EDID_SOURCE" -ef "$KEPT_EDID" ]] || return 0
    install -m 644 "$EDID_SOURCE" "$KEPT_EDID"
}

# Keeps the EDID for --boot and --reset; with systemd, a service sets it again at every boot. The
# output goes to a temporary file first, so a power cut leaves the old name or the new one, never
# an empty file
keep() {
    mkdir -p "$KEPT_FOLDER"
    keep_edid
    echo "$OUTPUT" > "$KEPT_OUTPUT.new"
    mv "$KEPT_OUTPUT.new" "$KEPT_OUTPUT"

    if ! systemd_running; then
        echo "Done: $OUTPUT has the new modes until the next boot; without systemd, nothing sets them again at boot."
        return
    fi

    install_service
    echo "Done: $OUTPUT has the new modes now and at every boot. To go back to the installed EDID: sudo bash $SCRIPT_COPY_PATH --reset"
}

# systemctl disable needs the unit file, so it runs while the file is there; with the file gone
# (deleted by hand), there is nothing left to disable. daemon-reload then drops the deleted unit.
# The unit exists only where systemctl wrote it, so no systemctl means no unit. With systemd not
# running (the machine booted with sysvinit since), disable still removes the unit's links itself,
# but daemon-reload fails, and there is no systemd to reload.
remove_service() {
    [[ -e "$SERVICE" ]] || return 0
    systemctl disable --quiet "$SERVICE_NAME"
    rm -f "$SERVICE"
    systemd_running || return 0
    systemctl daemon-reload
}

forget() {
    remove_service
    rm -f "$KEPT_EDID" "$KEPT_OUTPUT" "$SCRIPT_COPY"
}

set_now() {
    EDID_SOURCE="$1"
    OUTPUT="$2"
    check_edid "$EDID_SOURCE"
    check_output_name
    locate_output || fail "No output $OUTPUT: $NO_OUTPUT"
    [[ -e "$OVERRIDE" ]] || fail "No EDID override for $OUTPUT: $NO_OVERRIDE"

    echo "==> Setting the EDID of $OUTPUT"
    write_override "$EDID_SOURCE"
    reconnect
    check_taken "$EDID_SOURCE"
    keep
}

set_at_boot() (
    [[ -e "$KEPT_OUTPUT" ]] || { echo "No EDID kept: nothing to set."; return; }

    OUTPUT="$(cat "$KEPT_OUTPUT")"
    EDID_SOURCE="$KEPT_EDID"
    check_output_name
    check_edid "$EDID_SOURCE"
    ready="$(wait_for_output)"
    [[ -n "$ready" ]] || fail "No EDID override for $OUTPUT after $BOOT_WAIT_SECONDS s: $NO_OVERRIDE"
    locate_output

    write_override "$EDID_SOURCE"
    reconnect
    check_taken "$EDID_SOURCE"
    echo "$OUTPUT has the kept EDID."
)

# The service runs --boot before the login screen: failing, it would fail again at every boot,
# after the wait. It turns the service off and leaves the kept files for --reset.
give_up_at_boot() {
    echo "To go back to the installed EDID: sudo bash $SCRIPT_COPY_PATH --reset" >&2
    [[ ! -e "$SERVICE" ]] || turn_service_off
}

# Run as an EXIT trap, whose status the script does not exit with: says only what it did
turn_service_off() {
    systemctl disable --quiet "$SERVICE_NAME" && echo "$SERVICE_NAME is off, so the next boots do not wait for the output." >&2
}

# give_up_at_boot runs when set_at_boot fails, which stops the script through set -e
boot() {
    trap give_up_at_boot EXIT
    set_at_boot
    trap - EXIT
}

# Why the kernel kept the override, which says lockdown only when it is on
refuse_reset() {
    locked_down || { echo "The kernel refused to drop the EDID override of $OUTPUT now; $KEPT_GONE"; return; }
    echo "The kernel refused to drop the EDID override of $OUTPUT now (kernel lockdown); $KEPT_GONE"
}

reset() {
    [[ -e "$KEPT_OUTPUT" ]] || { echo "No EDID kept: the installed one is in use."; return; }

    OUTPUT="$(cat "$KEPT_OUTPUT")"
    forget
    # An empty or broken name (emptied by a power cut while an older version wrote it, or edited by
    # hand): with the kept EDID forgotten, there is no output to touch now
    valid_output_name || { echo "The kept EDID is gone; the installed one comes back at the next boot (the kept output, '$OUTPUT', is no output name)."; return; }
    has_override || { echo "The kept EDID is gone; the installed one comes back at the next boot."; return; }

    # Exactly the five bytes: the kernel resets only on "reset" with no newline. Under lockdown the
    # kernel refuses it; with the kept EDID forgotten, the installed one still comes back at the next
    # boot, so install-edid.sh, which runs --reset, goes on
    { printf reset > "$OVERRIDE"; } 2> /dev/null || { refuse_reset; return; }
    reconnect
    echo "$OUTPUT is back to the installed EDID."
}

USAGE="Usage: set-edid.sh EDID OUTPUT | --boot | --reset"

case "${1:-}" in
    --boot) boot ;;
    --reset) reset ;;
    "" | -*) fail "$USAGE" ;;
    *)
        [[ $# -eq 2 ]] || fail "$USAGE"
        set_now "$1" "$2"
        ;;
esac
