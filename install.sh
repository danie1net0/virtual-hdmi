#!/usr/bin/env bash
#
# install.sh
# Installs the Virtual monitor for the current user: app, icon, menu launcher and the
# virtual-monitor command in ~/.local/bin.
# Run without sudo. Only the EDID install and the automatic login ask for a password.
#
# Usage:
#   bash install.sh [--dev] [--dest-dir FOLDER] [--skip-check] [--uninstall] [--help]

set -euo pipefail

NAME="virtual-monitor"

# The folder with links resolved, and no doubled or trailing slash. cd -P resolves each link before
# the .. after it, as the kernel and rm do: a plain cd drops "link/.." from the text first, and
# lands elsewhere. CDPATH= keeps cd quiet: with an exported CDPATH it prints the folder, which pwd
# prints again.
physical() (
    CDPATH= cd -P -- "$1" && pwd
)

# The folder of the script that runs, which the checks below keep out of what --uninstall and the
# install delete. physical resolves the links among the folders of $0, but not a link to the file
# itself: run as ~/bin/install.sh, a link to a checkout's install.sh, the folder would be ~/bin, and
# the checkout would go unguarded. With bash -s (standard input) $0 is bash, and with bash <(...) a
# pipe: no file of a folder. So $0 must be a file, and no link.
PROJECT_FOLDER="$(physical "$(dirname "$0")")"
[[ -f "$0" && ! -L "$0" ]] || { echo "Run install.sh from its own folder, not through a link to the file nor from a pipe or standard input." >&2; exit 1; }

REPOSITORY="https://gitlab.com/danie1net0/virtual-hdmi"
# The system scripts in the repository, for the hints of --uninstall: the app folder is gone by then
SCRIPTS_URL="$REPOSITORY/-/raw/master/scripts"

# The launcher is named after the application id: Wayland docks find the icon of a window by its
# application id, which GTK takes from the application id (APPLICATION_ID in virtual_monitor/window.py).
APPLICATION_ID="br.app.VirtualMonitor"

# Names used by the old Portuguese-named version, cleaned up on user installs
LEGACY_NAME="monitor-virtual"
LEGACY_AUTOSTART_NAME="monitor-virtual-restaurar"
LEGACY_MODE_FILE="modo.json"

HELP="Virtual monitor installer

Usage: bash install.sh [options]

  --dev             Link to this folder (development).
  --dest-dir FOLDER Install into another data folder: no ~/.local/bin command, caches, autostart
                    or cleanup of the old install.
  --skip-check      Do not check the app dependencies.
  --uninstall       Remove the app, icon, launcher, command and the resolution autostart.
                    Turn automatic login off first: virtual-monitor --auto-login off
  --help, -h        Show this help.

With no options, installs a copy in ~/.local/share/${NAME} and the command ~/.local/bin/${NAME}.
Run without sudo."

DEVELOPMENT=0
SKIP_CHECK=0
UNINSTALL=0
DESTINATION=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        --help|-h) echo "$HELP"; exit 0 ;;
        --dev) DEVELOPMENT=1 ;;
        --skip-check) SKIP_CHECK=1 ;;
        --uninstall) UNINSTALL=1 ;;
        --dest-dir)
            [[ $# -ge 2 && -n "$2" && "$2" != -* ]] || { echo "--dest-dir needs a path." >&2; exit 1; }
            DESTINATION="$2"
            shift
            ;;
        *) echo "Unknown option: $1. Use --help." >&2; exit 1 ;;
    esac

    shift
done

[[ "$(id -u)" -ne 0 ]] || { echo "Run without sudo to install for your user." >&2; exit 1; }

# Absolute XDG path, or the default
xdg() (
    value="$1" default="$2"
    if [[ "$value" != /* ]]; then
        echo "$default"
        return
    fi

    echo "$value"
)

# The data folder: --dest-dir (created, made absolute) or the user's XDG one
data_folder() {
    if [[ -n "$DESTINATION" ]]; then
        mkdir -p "$DESTINATION"
        (CDPATH= cd -- "$DESTINATION" && pwd)
        return
    fi

    xdg "${XDG_DATA_HOME:-}" "$HOME/.local/share"
}

DATA="$(data_folder)"
CONFIGURATION_FOLDER="$(xdg "${XDG_CONFIG_HOME:-}" "$HOME/.config")"

APPLICATION_FOLDER="$DATA/$NAME"
ICON="$DATA/icons/hicolor/512x512/apps/$NAME.png"
LAUNCHER="$DATA/applications/$APPLICATION_ID.desktop"
# Name of the launcher up to v0.5.1, which Wayland docks did not match to the window
OLD_LAUNCHER="$DATA/applications/$NAME.desktop"
AUTOSTART="$CONFIGURATION_FOLDER/autostart/$NAME-restore.desktop"
COMMAND="$HOME/.local/bin/$NAME"

LEGACY_APPLICATION_FOLDER="$DATA/$LEGACY_NAME"
LEGACY_ICON="$DATA/icons/hicolor/512x512/apps/$LEGACY_NAME.png"
LEGACY_LAUNCHER="$DATA/applications/$LEGACY_NAME.desktop"
LEGACY_AUTOSTART="$CONFIGURATION_FOLDER/autostart/$LEGACY_AUTOSTART_NAME.desktop"
LEGACY_MODE="$CONFIGURATION_FOLDER/$LEGACY_NAME/$LEGACY_MODE_FILE"
MODE="$CONFIGURATION_FOLDER/$NAME/mode.json"

# awk functions that escape the app's path, which comes through the environment: awk reads it as
# it is, where & or \ would change a sed replacement or an awk -v value. escaped puts prefix before
# each of characters in value. exec_argument follows the Desktop Entry spec: the path is a quoted
# argument, where ", `, $ and \ take a backslash; then every \ of the value is doubled (string
# escaping) and every % ("%%" is a literal %). shell_word is one /bin/sh word: in single quotes
# (\047), each ' as '\''. virtual_monitor/choice.py escapes the Exec of its autostart the same way.
ESCAPING='
    function escaped(value, characters, prefix,    result, position, character) {
        result = ""
        for (position = 1; position <= length(value); position++) {
            character = substr(value, position, 1)
            if (index(characters, character)) {
                result = result prefix
            }
            result = result character
        }
        return result
    }
    function exec_argument(value) {
        return escaped(escaped("\"" escaped(value, "\"`$\\", "\\") "\"", "\\", "\\"), "%", "%")
    }
    function shell_word(value) {
        return "\047" escaped(value, "\047", "\047\\\047") "\047"
    }
'

# The Exec value of the launcher and the autostart: python3 and the app, escaped (ESCAPING)
application_exec() {
    APPLICATION_PATH="$APPLICATION_FOLDER/$NAME.py" awk "$ESCAPING"'BEGIN { print "python3 " exec_argument(ENVIRON["APPLICATION_PATH"]) }'
}

# The same for /bin/sh, in the virtual-monitor command
application_command() {
    APPLICATION_PATH="$APPLICATION_FOLDER/$NAME.py" awk "$ESCAPING"'BEGIN { print "python3 " shell_word(ENVIRON["APPLICATION_PATH"]) }'
}

# With --dest-dir the install is standalone: no ~/.local/bin command, and it leaves the user's
# caches, autostart and old install alone
is_user_install() {
    [[ -z "$DESTINATION" ]]
}

update_caches() {
    is_user_install || return 0

    if command -v gtk-update-icon-cache >/dev/null; then
        gtk-update-icon-cache -q -t "$DATA/icons/hicolor" 2>/dev/null || echo "Warning: gtk-update-icon-cache failed; the icon may show only after logging in again."
    fi

    if command -v update-desktop-database >/dev/null; then
        update-desktop-database "$DATA/applications" 2>/dev/null || echo "Warning: update-desktop-database failed; the launcher may show only after logging in again."
    fi
}

# Removes the files of the old Portuguese-named install (user installs only)
remove_legacy() {
    is_user_install || return 0
    rm -rf "$LEGACY_APPLICATION_FOLDER"
    rm -f "$LEGACY_ICON" "$LEGACY_LAUNCHER" "$LEGACY_AUTOSTART"
}

remove_autostart() {
    is_user_install || return 0
    rm -f "$AUTOSTART"
}

remove_command() {
    is_user_install || return 0
    rm -f "$COMMAND"
}

# The virtual-monitor command: runs the app with its arguments, from any folder (user installs only).
# A link there (to a checkout, say) is removed first: > would write through it, into its target.
install_command() {
    is_user_install || return 0
    mkdir -p "$(dirname "$COMMAND")"
    rm -f "$COMMAND"
    printf '#!/bin/sh\nexec %s "$@"\n' "$(application_command)" > "$COMMAND"
    chmod 755 "$COMMAND"
    echo "Command installed: $COMMAND"
    warn_path
}

# ~/.local/bin enters PATH at the next login on most distributions, if it exists by then
warn_path() {
    case ":$PATH:" in *":$(dirname "$COMMAND"):"*) return 0 ;; esac
    echo "$(dirname "$COMMAND") is not in PATH yet: log in again, or run it as $COMMAND"
}

uninstall() {
    rm -rf "$APPLICATION_FOLDER"
    rm -f "$ICON" "$LAUNCHER" "$OLD_LAUNCHER"
    remove_command
    remove_autostart
    remove_legacy
    update_caches

    echo "Removed: $APPLICATION_FOLDER, $ICON, $LAUNCHER"
    is_user_install && echo "Removed: $COMMAND"
    echo "The remembered resolution stays in $CONFIGURATION_FOLDER/$NAME; delete it if you no longer want it."
    echo "A size set with --size stays at every boot until: sudo bash /usr/local/lib/virtual-monitor/set-edid.sh --reset"
    echo "Automatic login turned on with --auto-login stays on: anyone at the machine gets the desktop without a password. To turn it off:"
    echo "  curl -fsSL $SCRIPTS_URL/auto-login.sh | sudo bash -s -- \$USER off"
    echo "The EDID of --install-edid stays (in /lib/firmware/edid, the kernel parameters and the boot image); how to remove it: $SCRIPTS_URL/install-edid.sh (its header)"
    exit 0
}

GTK_CHECK='import gi; gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")'
# The window uses Adw.AlertDialog (libadwaita 1.5), and SwitchRow, ToolbarView and NavigationView (1.4)
ADWAITA_CHECK='import gi; gi.require_version("Adw", "1"); from gi.repository import Adw; raise SystemExit(Adw.get_minor_version() < 5)'

check_dependencies() {
    [[ $SKIP_CHECK -eq 1 ]] && return 0
    command -v python3 >/dev/null || { echo "Missing python3." >&2; exit 1; }

    if ! python3 -c "$GTK_CHECK" 2>/dev/null; then
        echo "GTK 4 or libadwaita for Python is missing. Install them with:" >&2
        echo "  Debian, Ubuntu, Armbian: sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1" >&2
        echo "  Fedora: sudo dnf install python3-gobject gtk4 libadwaita" >&2
        echo "  Arch: sudo pacman -S python-gobject gtk4 libadwaita" >&2
        exit 1
    fi

    if ! python3 -c "$ADWAITA_CHECK" 2>/dev/null; then
        echo "The window needs libadwaita 1.5 or newer, and this system has an older one (Debian 12 has 1.2)." >&2
        echo "Debian 13, Ubuntu 24.04, Fedora 40 and later have it. The command works without it: bash install.sh --skip-check" >&2
        exit 1
    fi

    command -v pkexec >/dev/null || echo "Warning: without pkexec the EDID Install button does not work (package policykit-1 or polkit)."
}

# Copies one app file into the staging folder; --dev links it to this checkout instead
stage_file() (
    file="$1"
    mkdir -p "$(dirname "$STAGING/application/$file")"
    if [[ $DEVELOPMENT -eq 1 ]]; then
        ln -s "$PROJECT_FOLDER/$file" "$STAGING/application/$file"
        return
    fi

    install -m 644 "$PROJECT_FOLDER/$file" "$STAGING/application/$file"
)

# Migrates the old Portuguese-named install: remembered resolution and autostart
migrate_legacy() {
    is_user_install || return 0
    if [[ -f "$LEGACY_MODE" && ! -e "$MODE" ]]; then
        mkdir -p "$(dirname "$MODE")"
        cp "$LEGACY_MODE" "$MODE"
        echo "Migrated: $LEGACY_MODE -> $MODE"
    fi

    # The old autostart sits in the same folder as the new one; a link there is removed, not written through
    [[ -e "$LEGACY_AUTOSTART" ]] || return 0
    rm -f "$AUTOSTART"
    cat > "$AUTOSTART" <<EOF
[Desktop Entry]
Type=Application
Name=Virtual monitor (restore resolution)
Exec=$(application_exec) --restore
NoDisplay=true
X-GNOME-Autostart-enabled=true
EOF
    echo "Autostart migrated: $AUTOSTART"
}

# A folder of the data folder that the install and --uninstall delete (NAME) cannot be inside this
# folder nor contain it; DESCRIPTION names it in the message. Both compared as physical paths: a
# trailing or doubled slash, or a link on the way (Silverblue's /home to /var/home, a --dest-dir
# through a link), would hide the one in the other. The / of a folder that is / itself goes before
# joining: //virtual-monitor and //* would match no path. The / of the pattern goes in its quotes:
# bash 5.2 matches nothing with "${PROJECT_FOLDER%/}"/* when that is empty.
refuse_project_in() (
    folder="${PHYSICAL_DATA%/}/$1"
    case "$folder/" in "${PROJECT_FOLDER%/}/"*) echo "$2 cannot be inside the project folder." >&2; exit 1 ;; esac
    case "$PROJECT_FOLDER/" in "$folder"/*) echo "$2 cannot contain the project folder." >&2; exit 1 ;; esac
)

# The folder of the old install goes too, on user installs (remove_legacy)
refuse_project_in_legacy() {
    is_user_install || return 0
    refuse_project_in "$LEGACY_NAME" "The old install folder ($LEGACY_NAME), which the install removes,"
}

mkdir -p "$DATA"
PHYSICAL_DATA="$(physical "$DATA")"
refuse_project_in "$NAME" "Destination"
refuse_project_in_legacy

if [[ $UNINSTALL -eq 1 ]]; then
    uninstall
fi

FILES=("$NAME.py" scripts/install-edid.sh scripts/set-edid.sh scripts/auto-login.sh)
for module in "$PROJECT_FOLDER"/virtual_monitor/*.py; do
    FILES+=("virtual_monitor/$(basename "$module")")
done

for project_file in "${FILES[@]}" "assets/$NAME.png" "data/$NAME.desktop"; do
    [[ -f "$PROJECT_FOLDER/$project_file" ]] || { echo "Missing file: $project_file" >&2; exit 1; }
done

check_dependencies

STAGING="$(mktemp -d "$DATA/.${NAME}-install-XXXXXX")"
trap 'rm -rf "$STAGING"' EXIT

for project_file in "${FILES[@]}"; do
    stage_file "$project_file"
done

[[ $DEVELOPMENT -eq 1 ]] || chmod 755 "$STAGING/application/$NAME.py" "$STAGING/application/scripts/"*.sh

install -m 644 "$PROJECT_FOLDER/assets/$NAME.png" "$STAGING/icon.png"

# Exec and Icon point to this install, escaped as the Desktop Entry spec asks (ESCAPING): Icon is a
# string, where every \ is doubled
EXEC="$(application_exec)" ICON_PATH="$ICON" awk "$ESCAPING"'
    /^Exec=/ { print "Exec=" ENVIRON["EXEC"]; next }
    /^Icon=/ { print "Icon=" escaped(ENVIRON["ICON_PATH"], "\\", "\\"); next }
    { print }
' "$PROJECT_FOLDER/data/$NAME.desktop" > "$STAGING/launcher.desktop"
chmod 644 "$STAGING/launcher.desktop"

mkdir -p "$(dirname "$ICON")" "$(dirname "$LAUNCHER")"
rm -rf "$APPLICATION_FOLDER"
mv "$STAGING/application" "$APPLICATION_FOLDER"
mv -f "$STAGING/icon.png" "$ICON"
mv -f "$STAGING/launcher.desktop" "$LAUNCHER"
rm -f "$OLD_LAUNCHER"

migrate_legacy
remove_legacy
install_command

update_caches

echo "App installed: $APPLICATION_FOLDER"
echo "Icon installed: $ICON"
echo "Launcher installed: $LAUNCHER"
echo "Open it from the menu (Virtual monitor), or run $NAME --help in a terminal."
