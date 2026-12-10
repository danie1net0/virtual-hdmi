#!/usr/bin/env bash
# Tests scripts/set-edid.sh with the system root in a temporary folder.
source "$(dirname "$0")/lib.sh"

SCRIPT="$PROJECT/scripts/set-edid.sh"
EDID="$PROJECT/edid/virtual-monitor.bin"
SERVICE_NAME="virtual-monitor-edid.service"

# The second GPU has the virtual monitor on HDMI-A-1. As decoys, the first GPU has an override for
# HDMI-A-1 and a card0-HDMI-A-1 folder with no status, and card1-HDMI-A-10 is another output.
machine() {
    new_case
    STATUS_FILE="$ROOT/sys/class/drm/card1-HDMI-A-1/status"
    OVERRIDE="$ROOT/sys/kernel/debug/dri/1/HDMI-A-1/edid_override"
    DECOY="$ROOT/sys/kernel/debug/dri/0/HDMI-A-1/edid_override"
    mkdir -p "$(dirname "$STATUS_FILE")" "$(dirname "$OVERRIDE")" "$(dirname "$DECOY")" "$ROOT/sys/class/drm/card1-HDMI-A-10" \
        "$ROOT/sys/class/drm/card0-HDMI-A-1"
    echo connected > "$STATUS_FILE"
    echo connected > "$ROOT/sys/class/drm/card1-HDMI-A-10/status"
    : > "$OVERRIDE"
    : > "$DECOY"
    # systemd runs the machine
    mkdir -p "$ROOT/run/systemd/system"
    # sleep records the status the desktop sees while it waits; meanwhile the driver reads the
    # override, so the output shows it once it comes back
    # od, which the sandbox's basic tools leave out, reads the EDIDs the script compares
    ln -s "$(command -v od)" "$STUBS/od"
    EDID_FILE="$ROOT/sys/class/drm/card1-HDMI-A-1/edid"
    READS_OVERRIDE="[[ ! -f '$OVERRIDE' || ! -d '$(dirname "$EDID_FILE")' ]] || cp '$OVERRIDE' '$EDID_FILE'"
    stub sleep "echo \"status: \$(cat '$STATUS_FILE')\" >> '$CALLS'; $READS_OVERRIDE"
    # As the real one, systemctl disable fails when the unit file is gone, and daemon-reload when
    # systemd does not run the machine
    stub systemctl "[[ \"\$1\" != disable || -e '$ROOT/etc/systemd/system/$SERVICE_NAME' ]] || exit 1; [[ \"\$1\" != daemon-reload || -d '$ROOT/run/systemd/system' ]] || { echo 'System has not been booted with systemd as init system (PID 1).' >&2; exit 1; }"
}

# systemctl installed, but systemd not running the machine (a Debian booted with sysvinit)
systemd_stopped() {
    rm -r "$ROOT/run/systemd/system"
}

# What --boot or --reset finds: the EDID and the output kept by an earlier run
kept() {
    mkdir -p "$ROOT/var/lib/virtual-monitor"
    cp "$EDID" "$ROOT/var/lib/virtual-monitor/edid.bin"
    echo "$1" > "$ROOT/var/lib/virtual-monitor/output"
}

# The kernel lockdown file, with the active mode in brackets
lockdown() {
    mkdir -p "$ROOT/sys/kernel/security"
    echo "$1" > "$ROOT/sys/kernel/security/lockdown"
}

# A driver that keeps its own EDID, as a virtual machine's video does: the output shows another one
ignoring_driver() {
    stub sleep "echo \"status: \$(cat '$STATUS_FILE')\" >> '$CALLS'"
    head -c 256 /dev/zero > "$EDID_FILE"
}

# A service and a script copy, as an earlier run left them
installed_service() {
    mkdir -p "$ROOT/etc/systemd/system" "$ROOT/usr/local/lib/virtual-monitor"
    : > "$ROOT/etc/systemd/system/$SERVICE_NAME"
    : > "$ROOT/usr/local/lib/virtual-monitor/set-edid.sh"
}

echo "# permissions and input"
machine
FAKE_UID=1000 run_script "$SCRIPT" "$EDID" HDMI-A-1
status_is 1 "fails without root"
contains "$ERRORS" "Run with sudo." "asks for sudo"
check "writes nothing without root" test ! -s "$OVERRIDE"

for arguments in "" "-x" "$EDID" "$EDID HDMI-A-1 extra"; do
    machine
    # shellcheck disable=SC2086
    run_script "$SCRIPT" $arguments
    status_is 1 "usage for: ${arguments:-no arguments}"
    contains "$ERRORS" "Usage: set-edid.sh EDID OUTPUT | --boot | --reset" "shows the usage for: ${arguments:-no arguments}"
done

# Without ROOT, as on a real machine; the usage stops it before it reads or writes anything
machine
UNSET_ROOT=1 run_script "$SCRIPT"
status_is 1 "runs without ROOT"
contains "$ERRORS" "Usage: set-edid.sh" "without ROOT, gets to the usage"
not_contains "$ERRORS" "unbound" "without ROOT, uses no unset variable"

machine
run_script "$SCRIPT" "$CASE/missing.bin" HDMI-A-1
status_is 1 "a missing EDID fails"
contains "$ERRORS" "missing.bin not found" "says which file is missing"

machine
mkdir -p "$CASE/folder.bin"
run_script "$SCRIPT" "$CASE/folder.bin" HDMI-A-1
status_is 1 "a folder is no EDID"
contains "$ERRORS" "folder.bin not found" "says the folder is not the EDID"

machine
printf 'short' > "$CASE/short.bin"
run_script "$SCRIPT" "$CASE/short.bin" HDMI-A-1
status_is 1 "a file that is not 256 bytes fails"
contains "$ERRORS" "is not 256 bytes" "explains the size"
check "does not write an invalid file" test ! -s "$OVERRIDE"

for output in "HDMI_A_1" "HDMI-A-1;reboot" "1HDMI-1" "HDMI-A-B-1" "HDMI-A"; do
    machine
    run_script "$SCRIPT" "$EDID" "$output"
    status_is 1 "rejects the output name $output"
    contains "$ERRORS" "Invalid OUTPUT: $output (like HDMI-A-1 or DP-1)" "explains the output name $output"
done

echo "# the output and its override"
machine
run_script "$SCRIPT" "$EDID" DP-1
status_is 1 "an output the machine does not have fails"
contains "$ERRORS" "No output DP-1: the outputs are the names after cardN- in /sys/class/drm" "says the output is not there"
not_called systemctl

machine
mkdir -p "$ROOT/sys/class/drm/card2-DP-1"
run_script "$SCRIPT" "$EDID" DP-1
status_is 1 "a folder with no status is no output"
contains "$ERRORS" "No output DP-1:" "says a folder with no status is no output"

machine
rm "$OVERRIDE"
run_script "$SCRIPT" "$EDID" HDMI-A-1
status_is 1 "an output with no override fails"
contains "$ERRORS" "No EDID override for HDMI-A-1: its driver has no EDID override (NVIDIA's own modules, for one), or debugfs is off. Install the modes instead and reboot: virtual-monitor --install-edid --modes '...'" "explains what to do instead"
check "does not touch the other GPU's override" test ! -s "$DECOY"
check "leaves the output connected" test "$(cat "$STATUS_FILE")" = connected

# The glob card[0-9]*-A-1 also finds card0-HDMI-A-1 and card1-HDMI-A-1: neither is the output A-1
machine
run_script "$SCRIPT" "$EDID" A-1
status_is 1 "an output name that ends another one is no output"
contains "$ERRORS" "No output A-1: the outputs are the names after cardN- in /sys/class/drm" "says A-1 is not HDMI-A-1"
check "does not write the override of HDMI-A-1 for A-1" test ! -s "$OVERRIDE"

# Only a folder named cardN-OUTPUT, N all digits, is the output: card1x-HDMI-A-1 and
# card0-XHDMI-A-1 are not HDMI-A-1, though they have a status
machine
mv "$ROOT/sys/class/drm/card1-HDMI-A-1" "$ROOT/sys/class/drm/card1x-HDMI-A-1"
mkdir -p "$ROOT/sys/class/drm/card0-XHDMI-A-1"
echo connected > "$ROOT/sys/class/drm/card0-XHDMI-A-1/status"
run_script "$SCRIPT" "$EDID" HDMI-A-1
status_is 1 "a card number with letters, or a longer output name, is no output"
contains "$ERRORS" "No output HDMI-A-1: the outputs are the names after cardN- in /sys/class/drm" "says card1x-HDMI-A-1 and card0-XHDMI-A-1 are not HDMI-A-1"
check "does not write an override for a folder that is not the output" test ! -s "$OVERRIDE"

echo "# setting an EDID"
# Under kernel lockdown debugfs still lists the override, but writing it fails: as a regular user,
# a file only root could write fails the same way
machine
lockdown "none integrity [confidentiality]"
chmod 444 "$OVERRIDE"
run_script "$SCRIPT" "$EDID" HDMI-A-1
status_is 1 "stops when the kernel refuses the override"
contains "$ERRORS" "The kernel refused the EDID for HDMI-A-1: kernel lockdown (Secure Boot turns it on in some distributions) refuses every write to debugfs. Install the modes instead and reboot: virtual-monitor --install-edid --modes '...'" "says the kernel refused it and what to do instead"
not_contains "$ERRORS" "Permission denied" "shows no bare error of the write"
check "keeps nothing when the kernel refuses the override" test ! -e "$ROOT/var/lib/virtual-monitor"
check "leaves the output connected when the kernel refuses the override" test "$(cat "$STATUS_FILE")" = connected
not_called systemctl

# With lockdown off, or with no lockdown file, a refused EDID is one the kernel did not take
for mode in "[none] integrity confidentiality" ""; do
    machine
    [[ -z "$mode" ]] || lockdown "$mode"
    chmod 444 "$OVERRIDE"
    run_script "$SCRIPT" "$EDID" HDMI-A-1
    status_is 1 "stops when the kernel refuses the override, lockdown: ${mode:-no file}"
    check "says only that the kernel refused the EDID, lockdown: ${mode:-no file}" test "$(cat "$ERRORS")" = "The kernel refused the EDID for HDMI-A-1 (is it a valid EDID?)"
    check "keeps nothing when the kernel refuses the EDID, lockdown: ${mode:-no file}" test ! -e "$ROOT/var/lib/virtual-monitor"
done

# The override takes no file: the script stops there
machine
rm "$OVERRIDE"
mkdir "$OVERRIDE"
run_script "$SCRIPT" "$EDID" HDMI-A-1
status_is 1 "stops when the override does not take the EDID"
contains "$ERRORS" "The kernel refused the EDID for HDMI-A-1 (is it a valid EDID?)" "says the override did not take the EDID"
check "keeps nothing when the override does not take the EDID" test ! -e "$ROOT/var/lib/virtual-monitor"
check "leaves the output connected when the override does not take the EDID" test "$(cat "$STATUS_FILE")" = connected

machine
run_script "$SCRIPT" "$EDID" HDMI-A-1
status_is 0 "sets the EDID"
check "writes the EDID to the override of the output's GPU" cmp "$EDID" "$OVERRIDE"
check "leaves the other GPU alone" test ! -s "$DECOY"
check "disconnects the output while it waits" test "$(grep '^status: ' "$CALLS")" = "status: off"
called "sleep 2"
check "waits only once" test "$(grep -c '^sleep' "$CALLS")" = 1
check "connects the output again" test "$(cat "$STATUS_FILE")" = on
check "keeps the EDID" cmp "$EDID" "$ROOT/var/lib/virtual-monitor/edid.bin"
check "the kept EDID is readable by everyone and writable by root only" test "$(ls -l "$ROOT/var/lib/virtual-monitor/edid.bin" | cut -c1-10)" = "-rw-r--r--"
check "keeps the output" test "$(cat "$ROOT/var/lib/virtual-monitor/output")" = HDMI-A-1
check "leaves no temporary file of the kept output" test ! -e "$ROOT/var/lib/virtual-monitor/output.new"
check "the root copy of the script is this script" cmp "$SCRIPT" "$ROOT/usr/local/lib/virtual-monitor/set-edid.sh"
check "the root copy is executable" test -x "$ROOT/usr/local/lib/virtual-monitor/set-edid.sh"
check "the service is exactly the expected unit" test "$(cat "$ROOT/etc/systemd/system/$SERVICE_NAME")" = "$(printf '%s\n' \
    '[Unit]' \
    'Description=Virtual monitor EDID chosen in the app' \
    'After=systemd-modules-load.service sys-kernel-debug.mount' \
    'Before=display-manager.service' \
    '' \
    '[Service]' \
    'Type=oneshot' \
    'ExecStart=/usr/bin/env bash /usr/local/lib/virtual-monitor/set-edid.sh --boot' \
    '' \
    '[Install]' \
    'WantedBy=multi-user.target')"
called "systemctl daemon-reload"
called "systemctl enable --quiet $SERVICE_NAME"
contains "$OUTPUT" "==> Setting the EDID of HDMI-A-1" "says what it sets"
contains "$OUTPUT" "Done: HDMI-A-1 has the new modes now and at every boot. To go back to the installed EDID: sudo bash /usr/local/lib/virtual-monitor/set-edid.sh --reset" "says how to go back"

# The calls and the override of the run above are cleared, so these checks see only this run
: > "$CALLS"
: > "$OVERRIDE"
run_script "$ROOT/usr/local/lib/virtual-monitor/set-edid.sh" "$EDID" HDMI-A-1
status_is 0 "sets the EDID again from the copy the service runs"
check "run from its copy, writes the EDID to the override" cmp "$EDID" "$OVERRIDE"
check "run from its copy, the copy stays this script" cmp "$SCRIPT" "$ROOT/usr/local/lib/virtual-monitor/set-edid.sh"
called "systemctl daemon-reload"
called "systemctl enable --quiet $SERVICE_NAME"

# The copy under another spelling of its path is still the copy: a string comparison would miss it
run_script "$ROOT/usr/local/lib/../lib/virtual-monitor/set-edid.sh" "$EDID" HDMI-A-1
status_is 0 "sets the EDID again from the copy, under another spelling of its path"
check "run from the copy under another spelling, the copy stays this script" cmp "$SCRIPT" "$ROOT/usr/local/lib/virtual-monitor/set-edid.sh"

# An output that cannot be turned off: the script stops there instead of keeping the EDID
machine
chmod 444 "$STATUS_FILE"
run_script "$SCRIPT" "$EDID" HDMI-A-1
status_is 1 "stops when the output cannot be turned off"
not_contains "$OUTPUT" "Done" "does not say Done when the output cannot be turned off"
check "keeps nothing when the output cannot be turned off" test ! -e "$ROOT/var/lib/virtual-monitor"

# The kernel takes the override, but the driver keeps its own EDID: nothing is kept, so no boot sets
# an EDID that changes nothing
for edid_file in zeros missing; do
    machine
    ignoring_driver
    [[ "$edid_file" == zeros ]] || rm "$EDID_FILE"
    run_script "$SCRIPT" "$EDID" HDMI-A-1
    status_is 1 "stops when the output does not show the new EDID, its EDID file: $edid_file"
    check "says the driver keeps its own EDID, its EDID file: $edid_file" test "$(cat "$ERRORS")" = "HDMI-A-1 does not show the new EDID: its driver keeps its own EDID, as a virtual machine's video does, so no EDID gives it new sizes."
    check "checks only once the output is back, its EDID file: $edid_file" test "$(cat "$STATUS_FILE")" = on
    check "keeps nothing when the driver keeps its own EDID, its EDID file: $edid_file" test ! -e "$ROOT/var/lib/virtual-monitor"
    not_called systemctl
    not_contains "$OUTPUT" "Done" "does not say Done when the driver keeps its own EDID, its EDID file: $edid_file"
done

# The output shows an EDID that differs in its last byte only: still not the new one
machine
stub sleep "echo \"status: \$(cat '$STATUS_FILE')\" >> '$CALLS'; { head -c 255 '$OVERRIDE'; printf x; } > '$EDID_FILE'"
run_script "$SCRIPT" "$EDID" HDMI-A-1
status_is 1 "stops when the output shows an EDID that differs in its last byte"

machine
kept DP-9
printf 'old' > "$ROOT/var/lib/virtual-monitor/edid.bin"
installed_service
run_script "$SCRIPT" "$EDID" HDMI-A-1
status_is 0 "sets an EDID over an earlier one"
check "replaces the kept EDID" cmp "$EDID" "$ROOT/var/lib/virtual-monitor/edid.bin"
check "replaces the kept output" test "$(cat "$ROOT/var/lib/virtual-monitor/output")" = HDMI-A-1
check "replaces the root copy" cmp "$SCRIPT" "$ROOT/usr/local/lib/virtual-monitor/set-edid.sh"
contains "$ROOT/etc/systemd/system/$SERVICE_NAME" "ExecStart=" "writes the service again"

# The EDID given is the kept one: it stays, and the output and the service are kept as well
machine
kept DP-9
run_script "$SCRIPT" "$ROOT/var/lib/virtual-monitor/edid.bin" HDMI-A-1
status_is 0 "sets the kept EDID itself"
check "writes the kept EDID to the override" cmp "$EDID" "$OVERRIDE"
check "the kept EDID stays as it was" cmp "$EDID" "$ROOT/var/lib/virtual-monitor/edid.bin"
check "keeps the output of the kept EDID" test "$(cat "$ROOT/var/lib/virtual-monitor/output")" = HDMI-A-1
check "writes the service for the kept EDID" test -e "$ROOT/etc/systemd/system/$SERVICE_NAME"
called "systemctl enable --quiet $SERVICE_NAME"

# The kept EDID under another spelling of its path, or through a link (edid-link.bin), is still the
# kept one: a string comparison would miss it
for spelling in var/lib/virtual-monitor/./edid.bin var/lib/../lib/virtual-monitor/edid.bin edid-link.bin; do
    machine
    kept DP-9
    ln -s "$ROOT/var/lib/virtual-monitor/edid.bin" "$ROOT/edid-link.bin"
    run_script "$SCRIPT" "$ROOT/$spelling" HDMI-A-1
    status_is 0 "sets the kept EDID given as $spelling"
    check "the kept EDID given as $spelling stays as it was" cmp "$EDID" "$ROOT/var/lib/virtual-monitor/edid.bin"
    check "keeps the output of the kept EDID given as $spelling" test "$(cat "$ROOT/var/lib/virtual-monitor/output")" = HDMI-A-1
done

machine
rm "$STUBS/systemctl"
run_script "$SCRIPT" "$EDID" HDMI-A-1
status_is 0 "sets the EDID without systemd"
check "writes the EDID without systemd" cmp "$EDID" "$OVERRIDE"
contains "$OUTPUT" "Done: HDMI-A-1 has the new modes until the next boot; without systemd, nothing sets them again at boot." "says it lasts until the next boot"
not_contains "$OUTPUT" "every boot" "does not promise every boot without systemd"
check "keeps the EDID for a later --boot" cmp "$EDID" "$ROOT/var/lib/virtual-monitor/edid.bin"
check "writes no service without systemd" test ! -e "$ROOT/etc/systemd/system/$SERVICE_NAME"
check "copies no script without systemd" test ! -e "$ROOT/usr/local/lib/virtual-monitor/set-edid.sh"

# With systemctl installed but systemd not running the machine, daemon-reload would fail after the
# new modes are live: the modes are set, as without systemctl. A file named system is no systemd.
for marker in "no /run/systemd/system" "a file /run/systemd/system"; do
    machine
    systemd_stopped
    [[ "$marker" != "a file /run/systemd/system" ]] || : > "$ROOT/run/systemd/system"
    run_script "$SCRIPT" "$EDID" HDMI-A-1
    status_is 0 "sets the EDID with systemd not running, $marker"
    check "writes the EDID with systemd not running, $marker" cmp "$EDID" "$OVERRIDE"
    check "connects the output again with systemd not running, $marker" test "$(cat "$STATUS_FILE")" = on
    contains "$OUTPUT" "Done: HDMI-A-1 has the new modes until the next boot; without systemd, nothing sets them again at boot." "says it lasts until the next boot with systemd not running, $marker"
    check "keeps the EDID for a later --boot with systemd not running, $marker" cmp "$EDID" "$ROOT/var/lib/virtual-monitor/edid.bin"
    check "writes no service with systemd not running, $marker" test ! -e "$ROOT/etc/systemd/system/$SERVICE_NAME"
    check "copies no script with systemd not running, $marker" test ! -e "$ROOT/usr/local/lib/virtual-monitor/set-edid.sh"
    not_called systemctl
done

echo "# at boot"
machine
run_script "$SCRIPT" --boot
status_is 0 "with nothing kept, --boot succeeds"
contains "$OUTPUT" "No EDID kept: nothing to set." "says there is nothing to set"
check "with nothing kept, leaves the override alone" test ! -s "$OVERRIDE"
not_called sleep

machine
kept HDMI-A-1
run_script "$SCRIPT" --boot
status_is 0 "sets the kept EDID at boot"
check "writes the kept EDID" cmp "$EDID" "$OVERRIDE"
check "disconnects the output at boot while it waits" test "$(grep '^status: ' "$CALLS")" = "status: off"
called "sleep 2"
check "connects the output again at boot" test "$(cat "$STATUS_FILE")" = on
contains "$OUTPUT" "HDMI-A-1 has the kept EDID." "says it set the kept EDID"
check "nothing goes to the errors when the kept EDID is set at boot" test ! -s "$ERRORS"
not_called systemctl

machine
kept HDMI-A-1
installed_service
run_script "$SCRIPT" --boot
status_is 0 "sets the kept EDID at boot with the service"
check "nothing goes to the errors when the service sets the kept EDID" test ! -s "$ERRORS"
not_called systemctl

# At boot, a driver that keeps its own EDID (the machine moved to a virtual machine) would fail every
# boot: the service goes off
machine
kept HDMI-A-1
installed_service
ignoring_driver
run_script "$SCRIPT" --boot
status_is 1 "fails at boot when the output does not show the kept EDID"
contains "$ERRORS" "HDMI-A-1 does not show the new EDID: its driver keeps its own EDID" "says at boot that the driver keeps its own EDID"
called "systemctl disable --quiet $SERVICE_NAME"
not_contains "$OUTPUT" "has the kept EDID" "does not say it set the kept EDID"

machine
kept "HDMI-A-1;reboot"
installed_service
run_script "$SCRIPT" --boot
status_is 1 "rejects a broken kept output"
contains "$ERRORS" "Invalid OUTPUT: HDMI-A-1;reboot" "explains the broken kept output"
called "systemctl disable --quiet $SERVICE_NAME"
check "keeps the broken kept output for --reset" test "$(cat "$ROOT/var/lib/virtual-monitor/output")" = "HDMI-A-1;reboot"

machine
kept HDMI-A-1
printf 'short' > "$ROOT/var/lib/virtual-monitor/edid.bin"
run_script "$SCRIPT" --boot
status_is 1 "rejects a broken kept EDID"
contains "$ERRORS" "is not 256 bytes" "explains the broken kept EDID"
check "does not write a broken kept EDID" test ! -s "$OVERRIDE"

# The driver lost the override (NVIDIA's own modules installed since): every boot would wait the 30 s
# before the login screen, and fail, so the service goes off; the kept files stay for --reset
machine
kept DP-1
installed_service
run_script "$SCRIPT" --boot
status_is 1 "fails when the output never shows up"
contains "$ERRORS" "No EDID override for DP-1 after 30 s:" "says how long it waited"
check "checks once a second for 30 s" test "$(grep -c '^sleep 1$' "$CALLS")" = 30
contains "$ERRORS" "To go back to the installed EDID: sudo bash /usr/local/lib/virtual-monitor/set-edid.sh --reset" "says at boot how to go back"
contains "$ERRORS" "$SERVICE_NAME is off, so the next boots do not wait for the output." "says the service is off"
called "systemctl disable --quiet $SERVICE_NAME"
check "disables the service only" test "$(grep -c '^systemctl' "$CALLS")" = 1
for file in var/lib/virtual-monitor/edid.bin var/lib/virtual-monitor/output "etc/systemd/system/$SERVICE_NAME" usr/local/lib/virtual-monitor/set-edid.sh; do
    check "keeps $file when --boot fails" test -e "$ROOT/$file"
done

# Run by hand with no service: it says how to go back and calls no systemctl
machine
kept DP-1
run_script "$SCRIPT" --boot
status_is 1 "fails with no service when the output never shows up"
contains "$ERRORS" "To go back to the installed EDID: sudo bash /usr/local/lib/virtual-monitor/set-edid.sh --reset" "says how to go back with no service"
not_contains "$ERRORS" "service is off" "does not say a service is off when there is none"
not_called systemctl

# Run by hand where systemd does not run the machine, --boot sets the kept EDID with no systemctl
machine
kept HDMI-A-1
systemd_stopped
run_script "$SCRIPT" --boot
status_is 0 "sets the kept EDID at boot with systemd not running"
check "writes the kept EDID with systemd not running" cmp "$EDID" "$OVERRIDE"
check "connects the output again at boot with systemd not running" test "$(cat "$STATUS_FILE")" = on
contains "$OUTPUT" "HDMI-A-1 has the kept EDID." "says it set the kept EDID with systemd not running"
not_called systemctl

# Failing with a unit left from when systemd ran, it still turns the unit off: disable needs no
# running systemd
machine
kept DP-1
installed_service
systemd_stopped
run_script "$SCRIPT" --boot
status_is 1 "fails with systemd not running when the output never shows up"
contains "$ERRORS" "To go back to the installed EDID: sudo bash /usr/local/lib/virtual-monitor/set-edid.sh --reset" "says how to go back with systemd not running"
called "systemctl disable --quiet $SERVICE_NAME"
check "keeps the kept EDID for --reset with systemd not running" cmp "$EDID" "$ROOT/var/lib/virtual-monitor/edid.bin"

# The driver loads while the script waits: the output shows up at the third check
machine
kept HDMI-A-1
mv "$ROOT/sys/class/drm/card1-HDMI-A-1" "$CASE/later"
stub sleep "count=\$(grep -c '^sleep 1' '$CALLS'); [[ \$count -lt 2 ]] || mv '$CASE/later' '$ROOT/sys/class/drm/card1-HDMI-A-1' 2> /dev/null; $READS_OVERRIDE; true"
run_script "$SCRIPT" --boot
status_is 0 "waits for the driver at boot"
check "stops waiting once the output is there" test "$(grep -c '^sleep 1$' "$CALLS")" = 2
check "writes the kept EDID once the output is there" cmp "$EDID" "$OVERRIDE"

# The output shows up during the last second of the wait: the check after it still finds it
machine
kept HDMI-A-1
mv "$ROOT/sys/class/drm/card1-HDMI-A-1" "$CASE/later"
stub sleep "count=\$(grep -c '^sleep 1' '$CALLS'); [[ \$count -lt 30 ]] || mv '$CASE/later' '$ROOT/sys/class/drm/card1-HDMI-A-1' 2> /dev/null; $READS_OVERRIDE; true"
run_script "$SCRIPT" --boot
status_is 0 "finds the output that shows up in the last second of the wait"
check "waits the whole 30 s for it" test "$(grep -c '^sleep 1$' "$CALLS")" = 30
check "writes the kept EDID once it is there, at the end of the wait" cmp "$EDID" "$OVERRIDE"

machine
kept HDMI-A-1
lockdown "none [integrity] confidentiality"
installed_service
chmod 444 "$OVERRIDE"
run_script "$SCRIPT" --boot
status_is 1 "fails at boot when the kernel refuses the override"
called "systemctl disable --quiet $SERVICE_NAME"
contains "$ERRORS" "The kernel refused the EDID for HDMI-A-1: kernel lockdown" "says at boot that the kernel refused it"
not_contains "$ERRORS" "Permission denied" "shows no bare error of the write at boot"
check "leaves the output connected at boot when the kernel refuses the override" test "$(cat "$STATUS_FILE")" = connected
check "keeps the kept EDID when the kernel refuses it at boot" cmp "$EDID" "$ROOT/var/lib/virtual-monitor/edid.bin"

echo "# going back"
machine
run_script "$SCRIPT" --reset
status_is 0 "with nothing kept, --reset succeeds"
contains "$OUTPUT" "No EDID kept: the installed one is in use." "says the installed EDID is in use"
not_called systemctl
check "with nothing kept, leaves the override alone" test ! -s "$OVERRIDE"

machine
kept HDMI-A-1
installed_service
cp "$EDID" "$OVERRIDE"
run_script "$SCRIPT" --reset
status_is 0 "goes back to the installed EDID"
check "drops the override with exactly the word reset, no newline" test "$(od -An -c "$OVERRIDE" | tr -d ' ')" = reset
check "disconnects the output while it waits on reset" test "$(grep '^status: ' "$CALLS")" = "status: off"
check "connects the output again on reset" test "$(cat "$STATUS_FILE")" = on
called "systemctl disable --quiet $SERVICE_NAME"
called "systemctl daemon-reload"
for file in var/lib/virtual-monitor/edid.bin var/lib/virtual-monitor/output "etc/systemd/system/$SERVICE_NAME" usr/local/lib/virtual-monitor/set-edid.sh; do
    check "removes $file" test ! -e "$ROOT/$file"
done
contains "$OUTPUT" "HDMI-A-1 is back to the installed EDID." "says it went back"

machine
kept DP-1
installed_service
run_script "$SCRIPT" --reset
status_is 0 "goes back when the output is gone"
check "removes the kept EDID when the output is gone" test ! -e "$ROOT/var/lib/virtual-monitor/edid.bin"
check "removes the service when the output is gone" test ! -e "$ROOT/etc/systemd/system/$SERVICE_NAME"
contains "$OUTPUT" "The kept EDID is gone; the installed one comes back at the next boot." "says when the installed EDID comes back"
not_called sleep

machine
kept HDMI-A-1
installed_service
rm "$OVERRIDE"
run_script "$SCRIPT" --reset
status_is 0 "goes back when the override is gone"
check "writes no override that is gone" test ! -e "$OVERRIDE"
contains "$OUTPUT" "The kept EDID is gone; the installed one comes back at the next boot." "says the installed EDID comes back at boot"
check "removes the kept EDID when the override is gone" test ! -e "$ROOT/var/lib/virtual-monitor/edid.bin"

# install-edid.sh runs --reset last: a refused override must not stop it, and with the kept EDID
# forgotten the installed one comes back at the next boot
machine
kept HDMI-A-1
installed_service
lockdown "none [integrity] confidentiality"
cp "$EDID" "$OVERRIDE"
chmod 444 "$OVERRIDE"
run_script "$SCRIPT" --reset
status_is 0 "goes back when the kernel refuses to drop the override"
check "says lockdown kept the override, and when the installed EDID comes back" test "$(cat "$OUTPUT")" = "The kernel refused to drop the EDID override of HDMI-A-1 now (kernel lockdown); with the kept EDID gone, the installed one comes back at the next boot."
check "nothing goes to the errors when the kernel refuses to drop the override" test ! -s "$ERRORS"
check "leaves the refused override as it was" cmp "$EDID" "$OVERRIDE"
check "leaves the output connected when the kernel refuses to drop the override" test "$(cat "$STATUS_FILE")" = connected
not_called sleep
for file in var/lib/virtual-monitor/edid.bin var/lib/virtual-monitor/output "etc/systemd/system/$SERVICE_NAME" usr/local/lib/virtual-monitor/set-edid.sh; do
    check "removes $file when the kernel refuses to drop the override" test ! -e "$ROOT/$file"
done
not_contains "$OUTPUT" "is back to the installed EDID" "does not say the installed EDID is back now"

# With lockdown off, or with no lockdown file, the refusal does not blame lockdown
for mode in "[none] integrity confidentiality" ""; do
    machine
    kept HDMI-A-1
    [[ -z "$mode" ]] || lockdown "$mode"
    cp "$EDID" "$OVERRIDE"
    chmod 444 "$OVERRIDE"
    run_script "$SCRIPT" --reset
    status_is 0 "goes back when the kernel refuses to drop the override, lockdown: ${mode:-no file}"
    check "says only that the kernel refused to drop the override, lockdown: ${mode:-no file}" test "$(cat "$OUTPUT")" = "The kernel refused to drop the EDID override of HDMI-A-1 now; with the kept EDID gone, the installed one comes back at the next boot."
    check "removes the kept EDID when the kernel refuses to drop the override, lockdown: ${mode:-no file}" test ! -e "$ROOT/var/lib/virtual-monitor/edid.bin"
done

machine
kept HDMI-A-1
installed_service
rm "$ROOT/etc/systemd/system/$SERVICE_NAME"
run_script "$SCRIPT" --reset
status_is 0 "goes back when the unit file was deleted by hand"
not_called "systemctl disable"
check "removes the kept EDID with no unit file" test ! -e "$ROOT/var/lib/virtual-monitor/edid.bin"
check "removes the script copy with no unit file" test ! -e "$ROOT/usr/local/lib/virtual-monitor/set-edid.sh"

# A unit left from when systemd ran, on a machine booted with sysvinit since: disable removes its
# links with no systemd running, daemon-reload would fail, and the kept EDID goes all the same
machine
kept HDMI-A-1
installed_service
systemd_stopped
cp "$EDID" "$OVERRIDE"
run_script "$SCRIPT" --reset
status_is 0 "goes back with systemd not running"
called "systemctl disable --quiet $SERVICE_NAME"
not_called "systemctl daemon-reload"
for file in var/lib/virtual-monitor/edid.bin var/lib/virtual-monitor/output "etc/systemd/system/$SERVICE_NAME" usr/local/lib/virtual-monitor/set-edid.sh; do
    check "removes $file with systemd not running" test ! -e "$ROOT/$file"
done
check "drops the override with systemd not running" test "$(od -An -c "$OVERRIDE" | tr -d ' ')" = reset
contains "$OUTPUT" "HDMI-A-1 is back to the installed EDID." "says it went back with systemd not running"

machine
kept HDMI-A-1
systemd_stopped
run_script "$SCRIPT" --reset
status_is 0 "goes back with systemd not running and no unit"
not_called systemctl
check "removes the kept EDID with systemd not running and no unit" test ! -e "$ROOT/var/lib/virtual-monitor/edid.bin"

machine
kept HDMI-A-1
rm "$STUBS/systemctl"
run_script "$SCRIPT" --reset
status_is 0 "goes back without systemd"
check "removes the kept output without systemd" test ! -e "$ROOT/var/lib/virtual-monitor/output"

# A broken or empty kept output (a power cut while an older version wrote it): --reset still
# forgets everything, so install-edid.sh, which runs it last, goes on, and touches no output
for broken in "HDMI-A-1;reboot" ""; do
    machine
    kept "$broken"
    installed_service
    cp "$EDID" "$OVERRIDE"
    run_script "$SCRIPT" --reset
    status_is 0 "goes back with the kept output '$broken'"
    for file in var/lib/virtual-monitor/edid.bin var/lib/virtual-monitor/output "etc/systemd/system/$SERVICE_NAME" usr/local/lib/virtual-monitor/set-edid.sh; do
        check "removes $file with the kept output '$broken'" test ! -e "$ROOT/$file"
    done
    called "systemctl disable --quiet $SERVICE_NAME"
    contains "$OUTPUT" "The kept EDID is gone; the installed one comes back at the next boot (the kept output, '$broken', is no output name)." "says the kept output '$broken' is no output name"
    check "leaves the override alone with the kept output '$broken'" cmp "$EDID" "$OVERRIDE"
    check "leaves the output connected with the kept output '$broken'" test "$(cat "$STATUS_FILE")" = connected
    not_called sleep
done

summary
