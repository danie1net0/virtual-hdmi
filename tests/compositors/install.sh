#!/usr/bin/env bash
# Installs what a session of tests/compositors/run.sh needs: its packages, its configuration and
# the user tester, who runs the checks. run.sh runs it as root before the checks, and
# tests/compositors/Dockerfile runs it to build the image of a session, so that a CI job on that
# image installs nothing.
#
#   bash tests/compositors/install.sh x11|gnome|cinnamon|kde|sway
#
# It leaves a mark with the session and its own checksum. Where the mark of this very script is
# (an image built from it), it does nothing; with no mark, or the mark of another session or of an
# older script, it installs. It refuses to run outside a container, since it changes the system.
# ROOT= is the root of the system, for the tests (tests/test_compositors_install.py).

set -euo pipefail

SCRIPT="$(CDPATH= cd -- "$(dirname "$0")" && pwd)/$(basename "$0")"
SESSION="${1:-}"
ROOT="${ROOT:-}"
MARK="$ROOT/var/lib/virtual-monitor-compositors"

fail() {
    echo "install.sh ($SESSION): $*" >&2
    exit 1
}

usage() {
    echo "Usage: bash tests/compositors/install.sh x11|gnome|cinnamon|kde|sway" >&2
    exit 2
}

# An image build has neither file: tests/compositors/Dockerfile sets container, the variable by
# which systemd knows one
inside_container() {
    [[ -f "$ROOT/.dockerenv" || -f "$ROOT/run/.containerenv" || -n "${container:-}" ]]
}

xorg_packages() {
    echo "xserver-xorg-core xserver-xorg-video-dummy x11-xserver-utils"
}

packages() {
    case "$SESSION" in
        x11) echo "python3 $(xorg_packages)" ;;
        gnome) echo "python3 python3-gi gir1.2-glib-2.0 dbus mutter xvfb libglib2.0-bin" ;;
        cinnamon) echo "python3 python3-gi gir1.2-glib-2.0 dbus muffin cinnamon-settings-daemon libglib2.0-bin $(xorg_packages)" ;;
        kde) echo "python3 dbus kwin-wayland libkscreen-bin qt6-wayland wlr-randr" ;;
        sway) echo "python3 sway wlr-randr xwayland x11-xserver-utils libkscreen-bin qt6-wayland" ;;
    esac
}

# The dummy driver has no EDID, so the monitor ranges let it offer its whole list of modes
prepare_x11() {
    mkdir -p "$ROOT/etc/X11/xorg.conf.d"
    cat > "$ROOT/etc/X11/xorg.conf.d/10-dummy.conf" <<'CONFIGURATION'
Section "Device"
    Identifier "dummy"
    Driver "dummy"
    VideoRam 256000
EndSection
Section "Monitor"
    Identifier "monitor"
    HorizSync 5.0 - 1000.0
    VertRefresh 5.0 - 200.0
EndSection
Section "Screen"
    Identifier "screen"
    Device "dummy"
    Monitor "monitor"
    DefaultDepth 24
    SubSection "Display"
        Depth 24
        Virtual 3840 2160
    EndSubSection
EndSection
CONFIGURATION
}

prepare_gnome() {
    :
}

prepare_cinnamon() {
    prepare_x11
}

# kwin_wayland has file capabilities, which a container without them refuses to run; a copy has none
prepare_kde() {
    cp "$ROOT/usr/bin/kwin_wayland" "$ROOT/usr/local/bin/kwin_wayland"
}

prepare_sway() {
    :
}

# A mirror that fails once is tried again, so it does not turn the pipeline red
install_packages() {
    apt-get -o Acquire::Retries=3 update -qq
    # shellcheck disable=SC2046
    DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::Retries=3 install -qq -y --no-install-recommends $(packages) > /dev/null
}

# What the mark holds once this script, as it is now, installed the session
current_mark() {
    echo "$SESSION $(cksum < "$SCRIPT")"
}

installed() {
    [[ -f "$MARK" && "$(cat "$MARK")" == "$(current_mark)" ]]
}

stop_when_installed() {
    installed || return 0

    echo "The $SESSION session is installed already."
    exit 0
}

case "$SESSION" in
    x11 | gnome | cinnamon | kde | sway) ;;
    *) usage ;;
esac

inside_container || fail "run it in a container: it changes the system"
[[ "$(id -u)" -eq 0 ]] || fail "run it as root: it installs packages"
stop_when_installed

echo "Installing what the $SESSION session needs."
install_packages
"prepare_$SESSION"
id tester > /dev/null 2>&1 || useradd --create-home tester

mkdir -p "$(dirname "$MARK")"
current_mark > "$MARK"
