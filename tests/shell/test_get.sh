#!/usr/bin/env bash
# Tests get.sh with curl and tar replaced by stubs: tar "extracts" an install.sh that records its call,
# or a copy of the project, whose install.sh runs.
source "$(dirname "$0")/lib.sh"

SCRIPT="$PROJECT/get.sh"
ARCHIVE="https://gitlab.com/danie1net0/virtual-hdmi/-/archive"

# stub_download [install.sh exit code]: curl prints the archive, tar writes install.sh into the -C
# folder. That install.sh records its call and, when it runs as a regular file of its own (as the real
# one must: no link, pipe or standard input), the file it runs as.
stub_download() {
    local code="${1:-0}"
    stub curl 'echo archive'
    cat > "$CASE/install.sh" <<EOF
echo "install.sh\${*:+ \$*}" >> "$CALLS"
[[ -f "\$0" && ! -L "\$0" ]] && echo "install.sh runs as the file \$0" >> "$CALLS"
exit $code
EOF
    stub tar "cat > /dev/null; mkdir -p \"\$3\"; cp '$CASE/install.sh' \"\$3/install.sh\""
}

# stub_project_download: curl prints the archive, tar copies into the -C folder the project files
# the real install.sh installs
stub_project_download() {
    stub curl 'echo archive'
    stub tar "cat > /dev/null; mkdir -p \"\$3\"; cd '$PROJECT' && cp -R install.sh virtual-monitor.py scripts virtual_monitor assets data \"\$3\""
}

# Folder tar extracted into, from its recorded call
work_folder() {
    sed -n 's/^tar -xz -C \(.*\) --strip-components=1$/\1/p' "$CALLS"
}

new_case
stub tar
run_script "$SCRIPT"
status_is 1 "fails without curl"
contains "$ERRORS" "Missing curl." "says curl is missing"
not_called tar

new_case
stub curl
run_script "$SCRIPT"
status_is 1 "fails without tar"
contains "$ERRORS" "Missing tar." "says tar is missing"
not_called curl

new_case
stub_download
VERSION="../evil" run_script "$SCRIPT"
status_is 1 "rejects a VERSION with a path"
contains "$ERRORS" "Invalid VERSION: ../evil" "names the invalid VERSION"
not_called curl

new_case
stub_download
run_script "$SCRIPT" --skip-check --dev
status_is 1 "rejects --dev"
contains "$ERRORS" "clone the repository" "explains how to use --dev"
not_called curl

new_case
stub_download
run_script "$SCRIPT"
status_is 0 "installs master by default"
called "curl -fsSL $ARCHIVE/master/virtual-hdmi-master.tar.gz"
check "extracts into a temporary folder" test -n "$(work_folder)"
called "install.sh"
called "install.sh runs as the file $(work_folder)/install.sh"
check "removes the temporary folder" test ! -e "$(work_folder)"
contains "$OUTPUT" "==> Installing" "says it is installing"

new_case
stub_download
VERSION="v0.2.0" run_script "$SCRIPT" --uninstall
status_is 0 "passes VERSION and the options on"
called "curl -fsSL $ARCHIVE/v0.2.0/virtual-hdmi-v0.2.0.tar.gz"
called "install.sh --uninstall"

new_case
stub_download
stub curl 'exit 22'
run_script "$SCRIPT"
check "a failed download fails" test "$STATUS" -ne 0
not_called install.sh

new_case
stub_download 3
run_script "$SCRIPT"
status_is 3 "returns the status of install.sh"
check "removes the temporary folder after a failure" test ! -e "$(work_folder)"

new_case
stub_download
VERSION=--dev run_script "$SCRIPT"
status_is 0 "a version that looks like an option is only a version"
called "install.sh"

new_case
stub_project_download
FAKE_UID=1000 run_script "$SCRIPT" --skip-check --dest-dir "$CASE/destination"
status_is 0 "the downloaded install.sh installs"
check "installs the app into --dest-dir" test -x "$CASE/destination/virtual-monitor/virtual-monitor.py"
contains "$OUTPUT" "App installed: $CASE/destination/virtual-monitor" "says where the app went"
check "removes the temporary folder after the install" test ! -e "$(work_folder)"

summary
