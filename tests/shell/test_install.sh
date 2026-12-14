#!/usr/bin/env bash
# Tests install.sh with HOME, XDG and caches in a temporary folder.
source "$(dirname "$0")/lib.sh"

SCRIPT="$PROJECT/install.sh"
NAME="virtual-monitor"
LEGACY="monitor-virtual"

# The folder with links resolved, as install.sh takes the project folder: through a link (macOS's
# /var to /private/var, where mktemp makes the cases) the links of --dev lead there
physical_path() {
    (CDPATH= cd -P -- "$1" && pwd)
}

# Regular user with its own HOME; python3 with GTK and pkexec present unless the case removes them
user() {
    new_case
    export HOME="$CASE/home"
    mkdir -p "$HOME"
    unset XDG_DATA_HOME XDG_CONFIG_HOME
    DATA="$HOME/.local/share"
    CONFIGURATION_FOLDER="$HOME/.config"
    stub id 'echo 1000'
    stub python3
    stub pkexec
    stub gtk-update-icon-cache
    stub update-desktop-database
}

application_folder() { echo "$DATA/$NAME"; }
icon() { echo "$DATA/icons/hicolor/512x512/apps/$NAME.png"; }
launcher() { echo "$DATA/applications/br.app.VirtualMonitor.desktop"; }
named_launcher() { echo "$DATA/applications/$NAME.desktop"; }
autostart() { echo "$CONFIGURATION_FOLDER/autostart/$NAME-restore.desktop"; }
command_file() { echo "$HOME/.local/bin/$NAME"; }
mode_file() { echo "$CONFIGURATION_FOLDER/$NAME/mode.json"; }
legacy_application_folder() { echo "$DATA/$LEGACY"; }
legacy_icon() { echo "$DATA/icons/hicolor/512x512/apps/$LEGACY.png"; }
legacy_launcher() { echo "$DATA/applications/$LEGACY.desktop"; }
legacy_autostart() { echo "$CONFIGURATION_FOLDER/autostart/monitor-virtual-restaurar.desktop"; }
legacy_mode_file() { echo "$CONFIGURATION_FOLDER/$LEGACY/modo.json"; }

# Leaves an old Portuguese-named install behind
make_legacy() {
    mkdir -p "$(legacy_application_folder)" "$(dirname "$(legacy_icon)")" "$(dirname "$(legacy_launcher)")" "$CONFIGURATION_FOLDER/autostart"
    echo old > "$(legacy_application_folder)/monitor-virtual.py"
    echo old > "$(legacy_icon)"
    echo old > "$(legacy_launcher)"
    printf '[Desktop Entry]\nType=Application\nExec=python3 "%s/monitor-virtual.py" --restore\n' "$(legacy_application_folder)" > "$(legacy_autostart)"
}

echo "# options"
user
run_script "$SCRIPT" --help
status_is 0 "--help exits with 0"
contains "$OUTPUT" "Virtual monitor installer" "--help shows the help"
contains "$OUTPUT" "Turn automatic login off first: virtual-monitor --auto-login off" "--help says to turn the automatic login off before uninstalling"

run_script "$SCRIPT" -h
status_is 0 "-h exits with 0"

run_script "$SCRIPT" --nothing
status_is 1 "unknown option fails"
contains "$ERRORS" "Unknown option: --nothing" "says which option"

run_script "$SCRIPT" --dest-dir
status_is 1 "--dest-dir without a path fails"

run_script "$SCRIPT" --dest-dir --dev
status_is 1 "--dest-dir followed by an option fails"
contains "$ERRORS" "--dest-dir needs a path." "explains --dest-dir"

run_script "$SCRIPT" --dest-dir ""
status_is 1 "--dest-dir with an empty path fails"
contains "$ERRORS" "--dest-dir needs a path." "explains the empty --dest-dir"
check "an empty --dest-dir installs nothing" test ! -e "$(application_folder)"

user
stub id 'echo 0'
run_script "$SCRIPT"
status_is 1 "fails as root"
contains "$ERRORS" "Run without sudo" "asks to run without sudo"
check "as root installs nothing" test ! -e "$(application_folder)"

echo "# user install"
user
mkdir -p "$DATA/applications"
echo old > "$(named_launcher)"
run_script "$SCRIPT"
status_is 0 "installs into ~/.local/share"
check "copies the executable launcher" test -x "$(application_folder)/$NAME.py"
check "copies the executable EDID installer" test -x "$(application_folder)/scripts/install-edid.sh"
check "copies the executable auto-login script" test -x "$(application_folder)/scripts/auto-login.sh"
check "copies the executable EDID switcher" test -x "$(application_folder)/scripts/set-edid.sh"
for module in "$PROJECT"/virtual_monitor/*.py; do
    check "copies virtual_monitor/$(basename "$module")" cmp "$module" "$(application_folder)/virtual_monitor/$(basename "$module")"
done

check "does not copy tests nor EDIDs" test ! -e "$(application_folder)/tests" -a ! -e "$(application_folder)/edid"
check "does not copy Python caches" test ! -e "$(application_folder)/virtual_monitor/__pycache__"
check "modules are not executable" test ! -x "$(application_folder)/virtual_monitor/displays.py"
check "installs the icon" cmp "$PROJECT/assets/$NAME.png" "$(icon)"
check "launcher points to the application" grep -qx "Exec=python3 \"$(application_folder)/$NAME.py\"" "$(launcher)"
check "launcher points to the icon" grep -qx "Icon=$(icon)" "$(launcher)"
check "launcher keeps the name" grep -qx "Name=Virtual monitor" "$(launcher)"
check "removes the launcher named after the command" test ! -e "$(named_launcher)"
called "gtk-update-icon-cache -q -t $DATA/icons/hicolor"
called "update-desktop-database $DATA/applications"
called "python3 -c import gi; gi.require_version(\"Gtk\", \"4.0\"); gi.require_version(\"Adw\", \"1\")"
called "python3 -c import gi; gi.require_version(\"Adw\", \"1\"); from gi.repository import Adw; raise SystemExit(Adw.get_minor_version() < 5)"
check "leaves no install leftovers" test -z "$(ls -A "$DATA" | grep '^\.virtual-monitor-install')"
check "creates no autostart" test ! -e "$(autostart)"
contains "$OUTPUT" "Open it from the menu" "says how to open it"
check "installs the executable command" test -x "$(command_file)"
check "the command is exactly the expected script" test "$(cat "$(command_file)")" = "$(printf '%s\n' '#!/bin/sh' "exec python3 '$(application_folder)/$NAME.py' \"\$@\"")"
check "the launcher is the project's with Exec and Icon of the install" test "$(cat "$(launcher)")" = "$(sed -e "s#^Exec=.*#Exec=python3 \"$(application_folder)/$NAME.py\"#" -e "s#^Icon=.*#Icon=$(icon)#" "$PROJECT/data/$NAME.desktop")"
contains "$OUTPUT" "Command installed: $(command_file)" "says where the command is"
contains "$OUTPUT" "$HOME/.local/bin is not in PATH yet" "warns when ~/.local/bin is not in PATH"

stub python3 'exit 7'
: > "$CALLS"
PATH="$STUBS:$TOOLS_FOLDER" "$(command_file)" --list "two words" > /dev/null 2>&1
check "command passes its exit status" test $? -eq 7
called "python3 $(application_folder)/$NAME.py --list two words"
stub python3
if PATH=/usr/bin:/bin command -v python3 > /dev/null; then
    check "installed application works outside the project" env -i PATH=/usr/bin:/bin python3 "$(application_folder)/$NAME.py" --help
fi

echo 'old' > "$(application_folder)/leftover.py"
run_script "$SCRIPT"
status_is 0 "reinstalls over the previous one"
check "reinstall cleans old files" test ! -e "$(application_folder)/leftover.py"

# A command that is a link (to a checkout's virtual-monitor.py, say) is replaced, not written through
user
mkdir -p "$HOME/.local/bin" "$CASE/checkout"
echo "the checkout's app" > "$CASE/checkout/$NAME.py"
ln -s "$CASE/checkout/$NAME.py" "$(command_file)"
run_script "$SCRIPT"
status_is 0 "installs over a command that is a link"
check "leaves the target of the link alone" test "$(cat "$CASE/checkout/$NAME.py")" = "the checkout's app"
check "the command is a file of its own, no longer the link" test -f "$(command_file)" -a ! -L "$(command_file)"
check "the command that was a link is the expected script" test "$(cat "$(command_file)")" = "$(printf '%s\n' '#!/bin/sh' "exec python3 '$(application_folder)/$NAME.py' \"\$@\"")"

user
EXTRA_PATH="$HOME/.local/bin"
run_script "$SCRIPT"
unset EXTRA_PATH
status_is 0 "installs with ~/.local/bin in PATH"
not_contains "$OUTPUT" "is not in PATH yet" "does not warn when ~/.local/bin is in PATH"

user
export XDG_DATA_HOME="$CASE/data" XDG_CONFIG_HOME="$CASE/configuration"
DATA="$XDG_DATA_HOME"
run_script "$SCRIPT"
status_is 0 "respects XDG_DATA_HOME"
check "installs into XDG_DATA_HOME" test -f "$(application_folder)/$NAME.py"

user
export XDG_DATA_HOME="relative"
run_script "$SCRIPT"
check "ignores a relative XDG_DATA_HOME" test -f "$HOME/.local/share/$NAME/$NAME.py"
unset XDG_DATA_HOME

user
rm "$STUBS/gtk-update-icon-cache" "$STUBS/update-desktop-database"
run_script "$SCRIPT"
status_is 0 "installs without the cache tools"

user
stub gtk-update-icon-cache 'exit 1'
stub update-desktop-database 'exit 1'
run_script "$SCRIPT"
status_is 0 "cache failure does not stop the install"
contains "$OUTPUT" "Warning: gtk-update-icon-cache failed" "warns that the icon cache failed"
contains "$OUTPUT" "Warning: update-desktop-database failed" "warns that the launcher database failed"

echo "# migration from the Portuguese-named install"
user
make_legacy
mkdir -p "$(dirname "$(legacy_mode_file)")"
echo '{"connector": "HDMI-A-1", "mode": "old"}' > "$(legacy_mode_file)"
run_script "$SCRIPT"
status_is 0 "installs over an old install"
check "removes the old application folder" test ! -e "$(legacy_application_folder)"
check "removes the old icon" test ! -e "$(legacy_icon)"
check "removes the old launcher" test ! -e "$(legacy_launcher)"
check "removes the old autostart" test ! -e "$(legacy_autostart)"
check "copies the remembered resolution to mode.json" cmp "$(legacy_mode_file)" "$(mode_file)"
check "keeps the old modo.json" test -f "$(legacy_mode_file)"
check "the new autostart runs --restore, hidden from menus, and is exactly the expected entry" test "$(cat "$(autostart)")" = "$(printf '%s\n' '[Desktop Entry]' 'Type=Application' 'Name=Virtual monitor (restore resolution)' "Exec=python3 \"$(application_folder)/$NAME.py\" --restore" 'NoDisplay=true' 'X-GNOME-Autostart-enabled=true')"
contains "$OUTPUT" "Autostart migrated" "says it migrated the autostart"
contains "$OUTPUT" "Migrated: " "says it migrated the resolution"

# A data folder with every character that Exec escapes, and a ' for the command: the folder and its
# escaped form are the same as in tests/test_choice.py, so install.sh and the app write the same
# autostart Exec line. In the command the app is one sh word in single quotes, with ' as '\''.
TRICKY_FOLDER='R&D #1 \ say "hi" `x` $HOME 50% it'"'"'s'
ESCAPED_TRICKY_FOLDER='R&D #1 \\\\ say \\"hi\\" \\`x\\` \\$HOME 50%% it'"'"'s'
QUOTED_TRICKY_FOLDER='R&D #1 \ say "hi" `x` $HOME 50% it'"'\\''"'s'
user
export XDG_DATA_HOME="$CASE/$TRICKY_FOLDER"
DATA="$XDG_DATA_HOME"
make_legacy
stub x
run_script "$SCRIPT"
unset XDG_DATA_HOME
status_is 0 "installs into a data folder with every character that Exec escapes"
check "the migrated autostart escapes the app as the app's own autostart does" grep -qxF "Exec=python3 \"$CASE/$ESCAPED_TRICKY_FOLDER/$NAME/$NAME.py\" --restore" "$(autostart)"
check "the launcher escapes the app the same way" grep -qxF "Exec=python3 \"$CASE/$ESCAPED_TRICKY_FOLDER/$NAME/$NAME.py\"" "$(launcher)"
if command -v python3 > /dev/null; then
    check "the migrated autostart is byte for byte the one the app writes" test "$(cat "$(autostart)")" = "$(python3 -c '
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from virtual_monitor import choice
choice.LAUNCHER = Path(sys.argv[2])
print(choice.autostart_entry(), end="")' "$PROJECT" "$(application_folder)/$NAME.py")"
fi
check "the command has the app as one sh word" test "$(cat "$(command_file)")" = "$(printf '%s\n' '#!/bin/sh' "exec python3 '$CASE/$QUOTED_TRICKY_FOLDER/$NAME/$NAME.py' \"\$@\"")"
: > "$CALLS"
PATH="$STUBS:$TOOLS_FOLDER" "$(command_file)" --list > /dev/null 2>&1
called "python3 $CASE/$TRICKY_FOLDER/$NAME/$NAME.py --list"
not_called x

# An autostart that is a link is replaced by the migrated one, not written through
user
make_legacy
echo "elsewhere" > "$CASE/elsewhere.desktop"
ln -s "$CASE/elsewhere.desktop" "$(autostart)"
run_script "$SCRIPT"
status_is 0 "migrates the autostart over a link"
check "leaves the target of the autostart link alone" test "$(cat "$CASE/elsewhere.desktop")" = elsewhere
check "the migrated autostart is a file of its own, no longer the link" test -f "$(autostart)" -a ! -L "$(autostart)"
contains "$(autostart)" "--restore" "the migrated autostart over a link runs --restore"

user
make_legacy
mkdir -p "$(dirname "$(legacy_mode_file)")" "$(dirname "$(mode_file)")"
echo '{"mode": "old"}' > "$(legacy_mode_file)"
echo '{"mode": "new"}' > "$(mode_file)"
run_script "$SCRIPT"
status_is 0 "installs when mode.json already exists"
check "does not overwrite the existing mode.json" grep -q '"new"' "$(mode_file)"

user
mkdir -p "$(dirname "$(legacy_mode_file)")"
echo '{"mode": "old"}' > "$(legacy_mode_file)"
run_script "$SCRIPT"
status_is 0 "installs with only the old modo.json"
check "migrates modo.json without an old autostart" cmp "$(legacy_mode_file)" "$(mode_file)"
check "creates no autostart without an old one" test ! -e "$(autostart)"

user
mkdir -p "$(legacy_mode_file)"
run_script "$SCRIPT"
status_is 0 "installs with a folder where the old modo.json was"
check "a folder is no old modo.json" test ! -e "$(mode_file)"

user
run_script "$SCRIPT"
status_is 0 "installs with nothing old"
check "creates no mode.json without an old one" test ! -e "$(mode_file)"
check "creates no autostart with nothing old" test ! -e "$(autostart)"

echo "# dependencies"
user
stub python3 'exit 1'
run_script "$SCRIPT"
status_is 1 "fails without GTK 4"
contains "$ERRORS" "sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1" "shows the apt install"
contains "$ERRORS" "Fedora: sudo dnf install python3-gobject gtk4 libadwaita" "shows the dnf install"
contains "$ERRORS" "Arch: sudo pacman -S python-gobject gtk4 libadwaita" "shows the pacman install"
not_contains "$ERRORS" "libadwaita 1.5" "without GTK, does not get to the libadwaita version"
check "without GTK installs nothing" test ! -e "$(application_folder)"

user
stub python3 '[[ "$*" != *get_minor_version* ]]'
run_script "$SCRIPT"
status_is 1 "fails with a libadwaita older than 1.5"
contains "$ERRORS" "The window needs libadwaita 1.5 or newer" "says which libadwaita the window needs"
contains "$ERRORS" "The command works without it: bash install.sh --skip-check" "says how to install the command alone"
check "with an old libadwaita installs nothing" test ! -e "$(application_folder)"

user
rm "$STUBS/python3"
run_script "$SCRIPT"
status_is 1 "fails without python3"
contains "$ERRORS" "Missing python3." "says python3 is missing"

user
rm "$STUBS/python3"
run_script "$SCRIPT" --skip-check
status_is 0 "--skip-check does not check dependencies"

user
rm "$STUBS/pkexec"
run_script "$SCRIPT"
status_is 0 "installs without pkexec"
contains "$OUTPUT" "Warning: without pkexec" "warns about the missing pkexec"

echo "# --dest-dir and --dev"
user
make_legacy
mkdir -p "$(dirname "$(legacy_mode_file)")"
echo '{}' > "$(legacy_mode_file)"
echo "Exec=existing" > "$(autostart)"
DATA="$CASE/destination"
run_script "$SCRIPT" --skip-check --dest-dir "$CASE/destination"
status_is 0 "installs into --dest-dir"
check "uses --dest-dir" test -x "$(application_folder)/$NAME.py"
check "--dest-dir points the launcher there" grep -qx "Exec=python3 \"$(application_folder)/$NAME.py\"" "$(launcher)"
not_called gtk-update-icon-cache
not_called update-desktop-database
check "--dest-dir leaves the autostart alone" grep -qx "Exec=existing" "$(autostart)"
check "--dest-dir installs no command" test ! -e "$(command_file)"
check "--dest-dir does not migrate modo.json" test ! -e "$(mode_file)"
check "--dest-dir leaves the old autostart" test -f "$CONFIGURATION_FOLDER/autostart/monitor-virtual-restaurar.desktop"
check "--dest-dir leaves the old application of the user" test -d "$HOME/.local/share/$LEGACY"

# The Desktop Entry spec: in a quoted Exec argument ", `, $ and \ take a backslash, then every \ of
# a value is doubled, and every % of Exec
user
DATA="$CASE/R&D #1 \\ data"
run_script "$SCRIPT" --skip-check --dest-dir "$DATA"
status_is 0 "installs into a folder with &, # and a backslash in its name"
check "the launcher runs the app in that folder, with the backslash escaped twice" grep -qxF "Exec=python3 \"$CASE/R&D #1 \\\\\\\\ data/$NAME/$NAME.py\"" "$(launcher)"
check "the launcher shows the icon in that folder, with the backslash escaped" grep -qxF "Icon=$CASE/R&D #1 \\\\ data/icons/hicolor/512x512/apps/$NAME.png" "$(launcher)"
check "the launcher has one Exec and one Icon line" test "$(grep -cE '^(Exec|Icon)=' "$(launcher)")" = 2

user
DATA="$CASE/"'say "hi" `x` $HOME 50%'
run_script "$SCRIPT" --skip-check --dest-dir "$DATA"
status_is 0 "installs into a folder with a double quote, backtick, dollar and percent in its name"
check "the launcher escapes the double quote, backtick and dollar in Exec, and doubles the percent" grep -qxF "Exec=python3 \"$CASE/"'say \\"hi\\" \\`x\\` \\$HOME 50%%'"/$NAME/$NAME.py\"" "$(launcher)"
check "the launcher keeps them as they are in Icon" grep -qxF "Icon=$(icon)" "$(launcher)"

cd "$CASE" || exit 1
run_script "$SCRIPT" --skip-check --dest-dir relative
cd - > /dev/null || exit 1
status_is 0 "relative --dest-dir"
check "relative --dest-dir becomes absolute in the launcher" grep -qx "Exec=python3 \"$CASE/relative/$NAME/$NAME.py\"" "$CASE/relative/applications/br.app.VirtualMonitor.desktop"

# With an exported CDPATH holding ., cd prints the folder it finds there, and pwd prints it again
user
cd "$CASE" || exit 1
CDPATH=.:/nowhere run_script "$SCRIPT" --skip-check --dest-dir relative
cd - > /dev/null || exit 1
status_is 0 "relative --dest-dir with an exported CDPATH"
check "with an exported CDPATH, relative --dest-dir is the one folder in the launcher" grep -qx "Exec=python3 \"$CASE/relative/$NAME/$NAME.py\"" "$CASE/relative/applications/br.app.VirtualMonitor.desktop"

user
DATA="$CASE/dev"
run_script "$SCRIPT" --skip-check --dev --dest-dir "$DATA"
status_is 0 "installs in dev mode"
check "dev links the launcher" test -L "$(application_folder)/$NAME.py"
check "dev links the modules" test -L "$(application_folder)/virtual_monitor/displays.py"
check "dev points to the project" test "$(readlink "$(application_folder)/virtual_monitor/displays.py" 2>/dev/null || ls -l "$(application_folder)/virtual_monitor/displays.py" | sed 's/.* -> //')" = "$(physical_path "$PROJECT")/virtual_monitor/displays.py"

copy_project() {
    mkdir -p "$1"
    cp -R "$PROJECT/install.sh" "$PROJECT/$NAME.py" "$PROJECT/virtual_monitor" "$PROJECT/scripts" "$PROJECT/data" "$PROJECT/assets" "$1/"
}

user
copy_project "$CASE/checkout"
chmod 644 "$CASE/checkout/$NAME.py" "$CASE/checkout/scripts/install-edid.sh" "$CASE/checkout/scripts/set-edid.sh" "$CASE/checkout/scripts/auto-login.sh"
run_script "$CASE/checkout/install.sh" --skip-check --dev --dest-dir "$CASE/linked"
status_is 0 "installs a checkout in dev mode"
check "dev mode leaves the checkout's file modes alone" test "$(ls -l "$CASE/checkout/$NAME.py" "$CASE/checkout/scripts/install-edid.sh" "$CASE/checkout/scripts/set-edid.sh" "$CASE/checkout/scripts/auto-login.sh" | cut -c1-10 | sort -u)" = "-rw-r--r--"

# The project folder from a relative path to install.sh, with an exported CDPATH holding .
user
copy_project "$CASE/checkout"
cd "$CASE" || exit 1
CDPATH=.:/nowhere run_script checkout/install.sh --skip-check --dev --dest-dir "$CASE/linked"
cd - > /dev/null || exit 1
status_is 0 "installs from a relative path to install.sh with an exported CDPATH"
check "with an exported CDPATH, dev links to the one project folder" test "$(readlink "$CASE/linked/$NAME/$NAME.py")" = "$(physical_path "$CASE/checkout")/$NAME.py"

user
copy_project "$CASE/clone"
run_script "$CASE/clone/install.sh" --skip-check --dest-dir "$CASE/clone/out"
status_is 1 "refuses a destination inside the project"
contains "$ERRORS" "Destination cannot be inside the project folder." "explains the destination inside the project"
check "does not install inside the project" test ! -e "$CASE/clone/out/$NAME"

user
copy_project "$CASE/outside/$NAME/subfolder/clone"
run_script "$CASE/outside/$NAME/subfolder/clone/install.sh" --skip-check --dest-dir "$CASE/outside"
status_is 1 "refuses a destination that contains the project"
contains "$ERRORS" "Destination cannot contain the project folder." "explains the destination that contains the project"
check "does not delete the project" test -f "$CASE/outside/$NAME/subfolder/clone/install.sh"

user
copy_project "$CASE/outside/$NAME/subfolder/clone"
run_script "$CASE/outside/$NAME/subfolder/clone/install.sh" --uninstall --dest-dir "$CASE/outside"
status_is 1 "--uninstall refuses a destination that contains the project"
contains "$ERRORS" "Destination cannot contain the project folder." "--uninstall explains the destination that contains the project"
check "--uninstall does not delete the project" test -f "$CASE/outside/$NAME/subfolder/clone/install.sh"

user
copy_project "$CASE/clone"
mkdir -p "$CASE/clone/out/$NAME"
run_script "$CASE/clone/install.sh" --uninstall --dest-dir "$CASE/clone/out"
status_is 1 "--uninstall refuses a destination inside the project"
check "--uninstall removes nothing inside the project" test -d "$CASE/clone/out/$NAME"

# The same checks on physical paths: a trailing or doubled slash, or a link on the way, must not
# hide a checkout in the destination, which the install and --uninstall would delete
INSIDE="Destination cannot be inside the project folder."
CONTAINS="Destination cannot contain the project folder."
LEGACY_INSIDE="The old install folder ($LEGACY), which the install removes, cannot be inside the project folder."
LEGACY_CONTAINS="The old install folder ($LEGACY), which the install removes, cannot contain the project folder."

# pwd as the scripts see it under with_fake_root: FAKE_ROOT is /, and a folder in it a folder of /.
# Here too, where no case sets FAKE_ROOT yet: an empty one leaves every folder as it is.
FAKE_ROOT=""
pwd() {
    local here
    here="$(builtin pwd)"
    case "$here" in
        "$FAKE_ROOT") echo / ;;
        "$FAKE_ROOT"/*) echo "${here:${#FAKE_ROOT}}" ;;
        *) echo "$here" ;;
    esac
}

# with_fake_root command...: runs the command with pwd and FAKE_ROOT exported to the scripts it runs
with_fake_root() {
    export -f pwd
    FAKE_ROOT="$FAKE_ROOT" "$@"
    export -n -f pwd
}

# checkout FOLDER: a copy of the project there, with a marker file the install knows nothing of
checkout() {
    CHECKOUT="$1"
    copy_project "$CHECKOUT"
    echo "keep me" > "$CHECKOUT/marker"
}

# refused message description: the run stopped with the message and left the checkout whole
refused() {
    status_is 1 "$2"
    contains "$ERRORS" "$1" "$2: says why"
    check "$2: leaves the checkout and its marker" test "$(cat "$CHECKOUT/marker" 2> /dev/null)" = "keep me"
}

for option in --skip-check --uninstall; do
    user
    checkout "$DATA/$NAME"
    XDG_DATA_HOME="$DATA/" run_script "$CHECKOUT/install.sh" "$option"
    refused "$INSIDE" "$option refuses an XDG_DATA_HOME with a trailing slash that holds the checkout"

    user
    checkout "$DATA/$NAME"
    XDG_DATA_HOME="$HOME/.local//share" run_script "$CHECKOUT/install.sh" "$option"
    refused "$INSIDE" "$option refuses an XDG_DATA_HOME with a doubled slash that holds the checkout"

    user
    checkout "$DATA/$NAME"
    ln -s "$DATA" "$CASE/data-link"
    XDG_DATA_HOME="$CASE/data-link" run_script "$CHECKOUT/install.sh" "$option"
    refused "$INSIDE" "$option refuses an XDG_DATA_HOME that links to the folder of the checkout"

    # Silverblue: HOME is /home/user, a link to /var/home/user, and the checkout is reached by the latter
    user
    mkdir -p "$CASE/var"
    mv "$HOME" "$CASE/var/home"
    ln -s "$CASE/var/home" "$HOME"
    checkout "$CASE/var/home/.local/share/$NAME"
    run_script "$CHECKOUT/install.sh" "$option"
    refused "$INSIDE" "$option refuses a HOME that links to the home of the checkout"

    user
    checkout "$CASE/destination/$NAME"
    ln -s "$CASE/destination" "$CASE/destination-link"
    run_script "$CHECKOUT/install.sh" "$option" --dest-dir "$CASE/destination-link"
    refused "$INSIDE" "$option refuses a --dest-dir that links to the folder of the checkout"

    user
    checkout "$CASE/destination/$NAME"
    ln -s "$CHECKOUT" "$CASE/checkout-link"
    run_script "$CASE/checkout-link/install.sh" "$option" --dest-dir "$CASE/destination"
    refused "$INSIDE" "$option refuses the destination of a checkout run through a link"

    user
    checkout "$CASE/outside/$NAME/subfolder/clone"
    ln -s "$CASE/outside" "$CASE/outside-link"
    run_script "$CHECKOUT/install.sh" "$option" --dest-dir "$CASE/outside-link"
    refused "$CONTAINS" "$option refuses a --dest-dir that links to a folder holding the checkout"

    # rm resolves a link before the .. after it: the data folder here is $CASE/elsewhere/share, not
    # $HOME/share, where a plain cd would take it to be
    user
    mkdir -p "$HOME/share" "$CASE/elsewhere/x"
    ln -s "$CASE/elsewhere/x" "$HOME/link"
    checkout "$CASE/elsewhere/share/$NAME"
    XDG_DATA_HOME="$HOME/link/../share" run_script "$CHECKOUT/install.sh" "$option"
    refused "$INSIDE" "$option refuses an XDG_DATA_HOME with a link before a .. that holds the checkout"

    # The same with the project run through a link before a ..: a plain cd takes it to be the copy
    # in $HOME/share
    user
    mkdir -p "$CASE/elsewhere/x"
    ln -s "$CASE/elsewhere/x" "$HOME/link"
    copy_project "$HOME/share/$NAME"
    checkout "$CASE/elsewhere/share/$NAME"
    XDG_DATA_HOME="$CASE/elsewhere/share" run_script "$HOME/link/../share/$NAME/install.sh" "$option"
    refused "$INSIDE" "$option refuses the destination of a checkout run through a link before a .."

    # The physical paths of a data folder or project folder that is / have no trailing slash to drop:
    # pwd, exported to the script, shows the folder FAKE_ROOT as / (the tests cannot write to /),
    # and the data folder is reached through a link, so that the install writes in FAKE_ROOT
    user
    mkdir -p "$CASE/fake-root"
    FAKE_ROOT="$(physical_path "$CASE/fake-root")"
    checkout "$FAKE_ROOT/$NAME"
    ln -s "$FAKE_ROOT" "$CASE/root-link"
    with_fake_root run_script "$CHECKOUT/install.sh" "$option" --dest-dir "$CASE/root-link"
    refused "$INSIDE" "$option refuses a data folder of / that holds the checkout"

    user
    mkdir -p "$CASE/fake-root"
    FAKE_ROOT="$(physical_path "$CASE/fake-root")"
    checkout "$FAKE_ROOT/$NAME/subfolder/clone"
    ln -s "$FAKE_ROOT" "$CASE/root-link"
    with_fake_root run_script "$CHECKOUT/install.sh" "$option" --dest-dir "$CASE/root-link"
    refused "$CONTAINS" "$option refuses a data folder of / whose $NAME holds the checkout"

    user
    mkdir -p "$CASE/fake-root/out"
    FAKE_ROOT="$(physical_path "$CASE/fake-root")"
    checkout "$FAKE_ROOT"
    ln -s "$FAKE_ROOT/out" "$CASE/out-link"
    with_fake_root run_script "$CHECKOUT/install.sh" "$option" --dest-dir "$CASE/out-link"
    refused "$INSIDE" "$option refuses any data folder for a checkout at /"
    check "$option leaves nothing in the checkout at /" test ! -e "$FAKE_ROOT/out/$NAME"

    # A user install and --uninstall delete the folder of the old install too
    user
    checkout "$(legacy_application_folder)"
    run_script "$CHECKOUT/install.sh" "$option"
    refused "$LEGACY_INSIDE" "$option refuses a checkout that is the folder of the old install"

    user
    checkout "$(legacy_application_folder)/subfolder/clone"
    run_script "$CHECKOUT/install.sh" "$option"
    refused "$LEGACY_CONTAINS" "$option refuses a checkout inside the folder of the old install"

    # --dest-dir leaves the old install alone, so a checkout in its place there is no old install
    user
    checkout "$CASE/destination/$LEGACY"
    run_script "$CHECKOUT/install.sh" "$option" --dest-dir "$CASE/destination"
    status_is 0 "$option --dest-dir runs from a checkout where the old install would be"
    check "$option --dest-dir leaves a checkout where the old install would be" test "$(cat "$CHECKOUT/marker")" = "keep me"
done

# Through a link before a .., bash runs the install.sh the link leads to: the files come from that
# checkout, not from the copy where the text drops "link/..", which is only the app folder of the
# data folder here. install_through_link OPTION... installs so, with --skip-check and the options.
install_through_link() {
    user
    mkdir -p "$CASE/elsewhere/x"
    ln -s "$CASE/elsewhere/x" "$HOME/link"
    copy_project "$HOME/share/$NAME"
    echo "# the other copy" > "$HOME/share/$NAME/$NAME.py"
    checkout "$CASE/elsewhere/share/$NAME"
    run_script "$HOME/link/../share/$NAME/install.sh" --skip-check "$@" --dest-dir "$HOME/share"
}

install_through_link
status_is 0 "installs from a checkout run through a link before a .."
check "through a link before a .., installs the app of the script that runs" cmp "$PROJECT/$NAME.py" "$HOME/share/$NAME/$NAME.py"
check "through a link before a .., leaves the checkout and its marker" test "$(cat "$CHECKOUT/marker")" = "keep me"

install_through_link --dev
status_is 0 "--dev installs from a checkout run through a link before a .."
check "--dev through a link before a .., links to the checkout of the script that runs" test "$(readlink "$HOME/share/$NAME/$NAME.py")" = "$(physical_path "$CHECKOUT")/$NAME.py"
check "--dev through a link before a .., leaves the checkout and its marker" test "$(cat "$CHECKOUT/marker")" = "keep me"

# Through a link to the file, the folder of $0 is the link's, not the checkout's, and from standard
# input or a pipe there is no file: each refuses to run, here with the checkout where --uninstall
# deletes the app
LINK_REFUSED="Run install.sh from its own folder, not through a link to the file nor from a pipe or standard input."

# run_bash description argument...: as run_script, for bash with these arguments (and the standard
# input of the call), named description in the transcript
run_bash() {
    local description="$1"
    shift
    env PATH="$STUBS:$TOOLS_FOLDER" bash "$@" > "$OUTPUT" 2> "$ERRORS"
    STATUS=$?
    add_to_transcript "$description"
}

for option in --skip-check --uninstall; do
    for link_name in install.sh install-virtual-monitor; do
        user
        checkout "$(application_folder)"
        mkdir -p "$HOME/bin"
        ln -s "$CHECKOUT/install.sh" "$HOME/bin/$link_name"
        run_script "$HOME/bin/$link_name" "$option"
        refused "$LINK_REFUSED" "$option refuses a run through a link to the file named $link_name"
    done

    user
    checkout "$(application_folder)"
    mkdir -p "$CASE/elsewhere"
    cd "$CASE/elsewhere" || exit 1
    run_bash "bash -s -- $option < install.sh" -s -- "$option" < "$CHECKOUT/install.sh"
    cd - > /dev/null || exit 1
    refused "$LINK_REFUSED" "$option refuses a run from standard input"

    user
    checkout "$(application_folder)"
    mkdir -p "$CASE/elsewhere"
    cd "$CASE/elsewhere" || exit 1
    run_bash "bash <(cat install.sh) $option" <(cat "$CHECKOUT/install.sh") "$option"
    cd - > /dev/null || exit 1
    refused "$LINK_REFUSED" "$option refuses a run from a pipe"

    # Linux gives <(...) as a link to the pipe; a named pipe, as macOS gives it, is no link
    user
    checkout "$(application_folder)"
    mkdir -p "$CASE/elsewhere"
    mkfifo "$CASE/elsewhere/install.sh"
    cat "$CHECKOUT/install.sh" > "$CASE/elsewhere/install.sh" &
    run_bash "bash install.sh $option, a named pipe" "$CASE/elsewhere/install.sh" "$option"
    refused "$LINK_REFUSED" "$option refuses a run from a named pipe"
done

echo "# project files"
user
COPY="$CASE/clone"
copy_project "$COPY"
rm -r "$COPY/assets"
run_script "$COPY/install.sh" --skip-check
status_is 1 "project without an icon fails"
contains "$ERRORS" "Missing file: assets/$NAME.png" "says which file is missing"

user
COPY="$CASE/clone"
copy_project "$COPY"
printf '%s\n' 'TryExec=python3' 'X-Icon=keep' >> "$COPY/data/$NAME.desktop"
run_script "$COPY/install.sh" --skip-check
check "rewrites only the Exec and Icon keys" test "$(tail -n 2 "$(launcher)")" = "$(printf '%s\n' 'TryExec=python3' 'X-Icon=keep')"

user
COPY="$CASE/clone"
copy_project "$COPY"
rm "$COPY/data/$NAME.desktop"
mkdir "$COPY/data/$NAME.desktop"
run_script "$COPY/install.sh" --skip-check
status_is 1 "a folder is no project file"
contains "$ERRORS" "Missing file: data/$NAME.desktop" "says the folder is not the file"

echo "# uninstall"
user
run_script "$SCRIPT"
mkdir -p "$CONFIGURATION_FOLDER/autostart" "$CONFIGURATION_FOLDER/$NAME"
echo "x" > "$(autostart)"
echo "{}" > "$(mode_file)"
make_legacy
echo old > "$(named_launcher)"
: > "$CALLS"
run_script "$SCRIPT" --uninstall
status_is 0 "removes everything"
check "application removed" test ! -e "$(application_folder)"
check "icon removed" test ! -e "$(icon)"
check "launcher removed" test ! -e "$(launcher)"
check "launcher named after the command removed" test ! -e "$(named_launcher)"
check "autostart removed" test ! -e "$(autostart)"
check "command removed" test ! -e "$(command_file)"
contains "$OUTPUT" "Removed: $(command_file)" "says the command was removed"
check "old application removed" test ! -e "$(legacy_application_folder)"
check "old icon removed" test ! -e "$(legacy_icon)"
check "old launcher removed" test ! -e "$(legacy_launcher)"
check "old autostart removed" test ! -e "$(legacy_autostart)"
check "remembered choice stays" test -f "$(mode_file)"
called "update-desktop-database $DATA/applications"
contains "$OUTPUT" "The remembered resolution stays in $CONFIGURATION_FOLDER/$NAME" "says where the choice stayed"
contains "$OUTPUT" "A size set with --size stays at every boot until: sudo bash /usr/local/lib/virtual-monitor/set-edid.sh --reset" "says how to undo a size set with --size"
contains "$OUTPUT" "how to remove it: https://gitlab.com/danie1net0/virtual-hdmi/-/raw/master/scripts/install-edid.sh (its header)" "says where to read how to remove the EDID, with the app gone"
contains "$OUTPUT" 'curl -fsSL https://gitlab.com/danie1net0/virtual-hdmi/-/raw/master/scripts/auto-login.sh | sudo bash -s -- $USER off' "says how to turn the automatic login off, with the app gone"

run_script "$SCRIPT" --uninstall
status_is 0 "uninstalling again does not fail"

user
mkdir -p "$CONFIGURATION_FOLDER/autostart"
echo "x" > "$(autostart)"
DATA="$CASE/destination"
run_script "$SCRIPT" --skip-check --dest-dir "$DATA"
run_script "$SCRIPT" --uninstall --dest-dir "$DATA"
status_is 0 "removes from --dest-dir"
check "removes the application from --dest-dir" test ! -e "$(application_folder)"
check "--dest-dir does not remove the user autostart" test -f "$(autostart)"
not_contains "$OUTPUT" "Removed: $(command_file)" "--dest-dir does not mention the command"

echo "# failures that do not stop the install"
user
stub gtk-update-icon-cache 'exit 1'
run_script "$SCRIPT" --skip-check
status_is 0 "a failing icon cache update does not stop the install"

echo "# permissions"
user
umask 077
run_script "$SCRIPT" --skip-check
umask 022
check "the launcher is readable by everyone" test "$(ls -l "$(launcher)" | cut -c1-10)" = "-rw-r--r--"

echo "# --dest-dir leaves the user's command alone"
user
run_script "$SCRIPT" --skip-check
run_script "$SCRIPT" --uninstall --dest-dir "$CASE/elsewhere"
check "keeps ~/.local/bin/virtual-monitor" test -x "$(command_file)"

echo "# a failing step stops the install"
user
stub install 'exit 1'
run_script "$SCRIPT" --skip-check
status_is 1 "stops when a file cannot be installed"
not_contains "$OUTPUT" "App installed" "does not say it installed"

summary
