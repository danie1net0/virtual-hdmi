#!/usr/bin/env bash
# Tests scripts/install-session.sh with the system root in a temporary folder.
source "$(dirname "$0")/lib.sh"

SCRIPT="$PROJECT/scripts/install-session.sh"
SERVICE="etc/systemd/system/keep-session.service"

new_case
stub systemctl
FAKE_UID=1000 run_script "$SCRIPT"
status_is 1 "fails without root"
contains "$ERRORS" "Run with sudo." "asks for sudo"
not_called systemctl

new_case
stub systemctl
run_script "$SCRIPT"
status_is 0 "installs the service"
check "copies keep-session.sh" cmp "$PROJECT/scripts/keep-session.sh" "$ROOT/usr/local/sbin/keep-session.sh"
check "installed script is executable" test -x "$ROOT/usr/local/sbin/keep-session.sh"
check "the service is exactly the expected unit, with the real path and not the test root" test "$(cat "$ROOT/$SERVICE")" = "$(printf '%s\n' \
    '[Unit]' \
    'Description=Keeps the GDM auto-login session active' \
    'After=gdm.service' \
    '' \
    '[Service]' \
    'Type=simple' \
    'ExecStart=/usr/local/sbin/keep-session.sh' \
    '' \
    '[Install]' \
    'WantedBy=graphical.target')"
not_contains "$ROOT/$SERVICE" "Wants=" "waits for GDM without starting it, so LightDM, when it replaced GDM, has seat0 alone"
called "systemctl daemon-reload"
called "systemctl enable keep-session.service"
check "reloads before enabling" test "$(grep '^systemctl' "$CALLS" | head -1)" = "systemctl daemon-reload"
contains "$OUTPUT" "journalctl -u keep-session" "shows where to see the log"

run_script "$SCRIPT"
status_is 0 "reinstalls over the previous one"

# From a relative path, with an exported CDPATH holding .: cd prints the folder it finds there,
# and pwd prints it again
new_case
stub systemctl
cd "$PROJECT" || exit 1
CDPATH=.:/nowhere run_script scripts/install-session.sh
cd - > /dev/null || exit 1
status_is 0 "installs from a relative path with an exported CDPATH"
check "with an exported CDPATH, copies keep-session.sh" cmp "$PROJECT/scripts/keep-session.sh" "$ROOT/usr/local/sbin/keep-session.sh"

# Run through a link before a ..: bash opens the script the link leads to, and a plain cd would take
# the folder to be the other copy, where the text drops "link/.."
new_case
stub systemctl
mkdir -p "$CASE/elsewhere/x" "$CASE/elsewhere/scripts" "$CASE/home/scripts"
ln -s "$CASE/elsewhere/x" "$CASE/home/link"
cp "$SCRIPT" "$PROJECT/scripts/keep-session.sh" "$CASE/elsewhere/scripts/"
cp "$SCRIPT" "$CASE/home/scripts/"
echo "# the other copy" > "$CASE/home/scripts/keep-session.sh"
run_script "$CASE/home/link/../scripts/install-session.sh"
status_is 0 "installs from a path with a link before a .."
check "through a link before a .., copies the keep-session.sh next to the script that runs" cmp "$PROJECT/scripts/keep-session.sh" "$ROOT/usr/local/sbin/keep-session.sh"

new_case
stub systemctl 'exit 1'
run_script "$SCRIPT"
status_is 1 "systemctl failure stops the install"
not_contains "$OUTPUT" "Done" "does not say it finished"

new_case
stub mkdir 'exit 1'
UNSET_ROOT=1 run_script "$SCRIPT"
status_is 1 "without ROOT, stops at the first write when it fails"
called "mkdir -p /usr/local/sbin /etc/systemd/system"

summary
