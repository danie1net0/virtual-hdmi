#!/usr/bin/env bash
# Runs the app against a real compositor with no screen. A switch and the scale are checked through
# the compositor's own tool, --next through the app's --list. Each SESSION covers one backend of
# virtual_monitor/displays.py:
#
#   x11       Xorg with the dummy driver, many modes    X11 (xrandr): switch, --next, and a stale
#                                                       wayland-0 left by a crashed compositor
#   gnome     Mutter nested on Xvfb, three dummy modes  GNOME (Mutter): switch, --next, scale
#   cinnamon  Muffin on Xorg with the dummy driver      Cinnamon (Muffin): switch, --next, scale,
#                                                       and --size through a mode xrandr adds
#   kde       KWin's virtual output, one mode           KDE Plasma (kscreen-doctor): scale, with
#                                                       wlr-randr installed, which KWin refuses
#   sway      sway headless, one mode                   Wayland (wlr-randr): scale, and --size
#                                                       through a custom mode
#
# The sway session also has xrandr, XWayland and kscreen-doctor with Qt's Wayland plugin. xrandr
# only reaches XWayland and must not take over: with wlr-randr failing, the app must refuse it and
# say why, and DISPLAY=:0 must not hide the Wayland session. kscreen-doctor is not tried with no
# KWin running. That kscreen-doctor is made to talk Wayland is only unit-tested: with Qt's
# Wayland plugin installed, Qt 6 talks Wayland anyway. Every session checks
# that a mode the output does not list is refused. The app runs with only XDG_RUNTIME_DIR set, as
# over SSH, so virtual_monitor/session.py finds the session.
#
# Usage, in a Debian 13 container (CI runs every session):
#   docker run --rm -v "$PWD:/project:ro" debian:trixie-slim bash /project/tests/compositors/run.sh SESSION
# As root it installs the packages of SESSION and runs itself again as the user tester. It refuses
# to run outside a container, since it changes the system and starts a session of its own.
#
# Not covered: COSMIC, which Debian does not package, and the output off and on of
# scripts/set-edid.sh, which needs a DRM device (tests/boot/run.sh has one).

set -euo pipefail

SCRIPT="$(CDPATH= cd -- "$(dirname "$0")" && pwd)/$(basename "$0")"
PROJECT_FOLDER="$(CDPATH= cd -- "$(dirname "$0")/../.." && pwd)"
SESSION="${1:-}"
X11_DISPLAY=":7"
XVFB_DISPLAY=":8"
GNOME_MODES="1920x1080@60:1280x720@60:2560x1440@60"
# A size that neither the dummy driver nor sway's headless output lists
CUSTOM_SIZE="1440x960"
WAIT_SECONDS=90

fail() {
    echo "FAIL ($SESSION): $*" >&2
    exit 1
}

usage() {
    echo "Usage: bash tests/compositors/run.sh x11|gnome|cinnamon|kde|sway" >&2
    exit 2
}

inside_container() {
    [[ -f /.dockerenv || -f /run/.containerenv ]]
}

expected_backend() {
    case "$SESSION" in
        x11) echo "X11 (xrandr)" ;;
        gnome) echo "GNOME (Mutter)" ;;
        cinnamon) echo "Cinnamon (Muffin)" ;;
        kde) echo "KDE Plasma (kscreen-doctor)" ;;
        sway) echo "Wayland (wlr-randr)" ;;
    esac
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
    mkdir -p /etc/X11/xorg.conf.d
    cat > /etc/X11/xorg.conf.d/10-dummy.conf <<'EOF'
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
EOF
}

prepare_gnome() {
    :
}

prepare_cinnamon() {
    prepare_x11
}

# kwin_wayland has file capabilities, which a container without them refuses to run; a copy has none
prepare_kde() {
    cp /usr/bin/kwin_wayland /usr/local/bin/kwin_wayland
}

prepare_sway() {
    :
}

# A mirror that fails once is tried again, so it does not turn the pipeline red
prepare_system() {
    apt-get -o Acquire::Retries=3 update -qq
    # shellcheck disable=SC2046
    DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::Retries=3 install -qq -y --no-install-recommends $(packages) > /dev/null
    "prepare_$SESSION"

    id tester > /dev/null 2>&1 || useradd --create-home tester
    exec su tester -c "bash '$SCRIPT' '$SESSION'"
}

# The app with only XDG_RUNTIME_DIR of the session, and DISPLAY when a check sets it
app() {
    env -i HOME="$HOME" PATH="$PATH" LANG=C.UTF-8 XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" PYTHONDONTWRITEBYTECODE=1 \
        ${DISPLAY:+"DISPLAY=$DISPLAY"} python3 "$PROJECT_FOLDER/virtual-monitor.py" "$@"
}

# The app may find another backend first, as xrandr on the Xvfb under Mutter, before the session is up
lists_with_expected_backend() {
    listing="$(app --list 2>&1)" || return 1
    [[ "$listing" == "session: $(expected_backend)"* ]]
}

wait_for_session() {
    deadline=$((SECONDS + WAIT_SECONDS))
    until lists_with_expected_backend; do
        [[ $SECONDS -lt $deadline ]] || fail "the app did not find $(expected_backend) in $WAIT_SECONDS seconds. Compositor log:
$(tail -n 20 "$XDG_RUNTIME_DIR/compositor.log")
The app said:
$listing"
        sleep 0.5
    done

    echo "$listing" | head -n 3
}

wayland_display() {
    find "$XDG_RUNTIME_DIR" -maxdepth 1 -type s -name 'wayland-[0-9]*' -exec basename {} \; | sort | head -n 1
}

start_bus() {
    dbus-daemon --session --fork --address="unix:path=$XDG_RUNTIME_DIR/bus" --print-pid > "$XDG_RUNTIME_DIR/bus.pid"
    export DBUS_SESSION_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/bus"
}

# A socket file that nothing listens on, as a Wayland compositor that crashed leaves behind
leave_stale_wayland_socket() {
    python3 -c 'import socket, sys; server = socket.socket(socket.AF_UNIX); server.bind(sys.argv[1]); server.close()' \
        "$XDG_RUNTIME_DIR/wayland-0"
}

start_xorg() {
    Xorg "$X11_DISPLAY" -noreset -nolisten tcp -logfile "$XDG_RUNTIME_DIR/xorg.log" > "$1" 2>&1 &
}

# Waits for the socket of the X server on display $1, whose output goes to the file $2
wait_for_x_server() {
    deadline=$((SECONDS + WAIT_SECONDS))
    until [[ -S "/tmp/.X11-unix/X${1#:}" ]]; do
        [[ $SECONDS -lt $deadline ]] || fail "the X server $1 did not start in $WAIT_SECONDS seconds:
$(tail -n 20 "$2")"
        sleep 0.2
    done
}

start_x11() {
    leave_stale_wayland_socket
    start_xorg "$XDG_RUNTIME_DIR/compositor.log"
}

start_gnome() {
    start_bus
    Xvfb "$XVFB_DISPLAY" -screen 0 3840x2160x24 > "$XDG_RUNTIME_DIR/xvfb.log" 2>&1 &
    wait_for_x_server "$XVFB_DISPLAY" "$XDG_RUNTIME_DIR/xvfb.log"

    DISPLAY="$XVFB_DISPLAY" MUTTER_DEBUG_DUMMY_MODE_SPECS="$GNOME_MODES" \
        mutter --nested --wayland --no-x11 > "$XDG_RUNTIME_DIR/compositor.log" 2>&1 &
}

# Muffin runs only in a session it knows the type of, and reads the touchscreen settings of
# cinnamon-settings-daemon
start_cinnamon() {
    start_bus
    start_xorg "$XDG_RUNTIME_DIR/xorg.output"
    wait_for_x_server "$X11_DISPLAY" "$XDG_RUNTIME_DIR/xorg.output"

    XDG_SESSION_TYPE=x11 DISPLAY="$X11_DISPLAY" muffin --replace > "$XDG_RUNTIME_DIR/compositor.log" 2>&1 &
}

start_kde() {
    start_bus
    kwin_wayland --virtual --no-lockscreen --width 1920 --height 1080 > "$XDG_RUNTIME_DIR/compositor.log" 2>&1 &
}

start_sway() {
    WLR_BACKENDS=headless WLR_LIBINPUT_NO_DEVICES=1 WLR_RENDERER=pixman \
        sway -c /dev/null > "$XDG_RUNTIME_DIR/compositor.log" 2>&1 &
}

# Lines of --list are "FLAGS ID ...", FLAGS being * (current) and + (preferred), or spaces
current_mode() {
    app --list | sed -n 's/^\*. \([^ ]*\) .*/\1/p'
}

other_mode() {
    app --list | sed -n 's/^ . \([^ ]*\) .*/\1/p' | head -n 1
}

mode_ids() {
    app --list | sed -n 's/^[ *][ +] \([^ ]*\) .*/\1/p'
}

# The mode --next goes to from reference: the one after it in the --list order, else the first
mode_after() {
    reference="$1"
    ids="$(mode_ids)" || fail "--list failed"
    first=""
    previous=""
    for id in $ids; do
        [[ -n "$first" ]] || first="$id"
        [[ "$previous" != "$reference" ]] || {
            echo "$id"
            return
        }
        previous="$id"
    done

    echo "$first"
}

check_refuses_unknown_mode() {
    status=0
    message="$(app --apply 1x1@1 --temp 2>&1)" || status=$?

    [[ $status -eq 1 && "$message" == *"does not list the mode 1x1@1"* ]] || fail "--apply 1x1@1 gave $status: $message"
}

# compositor_shows is the function that says whether the compositor has a size current
check_switch() {
    compositor_shows="$1"
    target="$(other_mode)" || fail "--list failed"
    [[ -n "$target" ]] || fail "the output lists only one mode"

    app --apply "$target" --temp

    [[ "$(current_mode)" == "$target" ]] || fail "--apply $target left $(current_mode) current"
    "$compositor_shows" "${target%%@*}" || fail "the compositor does not show ${target%%@*}"

    expected="$(mode_after "$target")"
    app --next --temp

    current="$(current_mode)" || fail "--list failed after --next"
    [[ -n "$current" && "$current" == "$expected" ]] || fail "--next went to '$current', not to $expected"
}

# compositor_scale is the function that prints the scale the compositor has
check_scale() {
    compositor_scale="$1"
    app --scale 2 --temp

    scale="$("$compositor_scale")" || fail "the compositor's tool did not give the scale"
    [[ "$scale" == 2.0 ]] || fail "--scale 2 left the scale at $scale"
}

xrandr_shows() {
    size="$1"
    DISPLAY="$X11_DISPLAY" xrandr --query | grep -E "^ +$size .*\*" > /dev/null
}

# The DisplayConfig of the session: Muffin, Mutter's fork, keeps Mutter's under its own name
display_config() {
    case "$SESSION" in
        gnome) echo org.gnome.Mutter.DisplayConfig ;;
        cinnamon) echo org.cinnamon.Muffin.DisplayConfig ;;
    esac
}

display_config_state() {
    service="$(display_config)"
    path="/${service//.//}"
    gdbus call --session --dest "$service" --object-path "$path" --method "$service.GetCurrentState"
}

display_config_shows() {
    size="$1"
    display_config_state | grep -E "'$size@[0-9.]+', [0-9]+, [0-9]+, [0-9.]+, [0-9.]+, \[[^]]*\], \{[^}]*'is-current': <true>" > /dev/null
}

# The logical monitors follow the monitors: (x, y, scale, transform, primary, [...], {...})
display_config_scale() {
    display_config_state | grep -o -E "\(0, 0, [0-9.]+, uint32" | sed -E 's/\(0, 0, ([0-9.]+), uint32/\1/' | head -n 1
}

wlr_scale() {
    WAYLAND_DISPLAY="$(wayland_display)" wlr-randr --json | python3 -c 'import json, sys; print(float(json.load(sys.stdin)[0]["scale"]))'
}

# The size of the current mode of the first output
wlr_size() {
    WAYLAND_DISPLAY="$(wayland_display)" wlr-randr --json \
        | python3 -c 'import json, sys; print(*["%dx%d" % (mode["width"], mode["height"]) for mode in json.load(sys.stdin)[0]["modes"] if mode["current"]])'
}

kscreen_scale() {
    WAYLAND_DISPLAY="$(wayland_display)" QT_QPA_PLATFORM=wayland kscreen-doctor -j 2> /dev/null \
        | python3 -c 'import json, sys; print(float(json.load(sys.stdin)["outputs"][0]["scale"]))'
}

# The app's --list, with tool failing at once; sets status and message
list_with_failing() {
    tool="$1"
    mkdir -p "$XDG_RUNTIME_DIR/failing"
    printf '#!/bin/sh\nexit 1\n' > "$XDG_RUNTIME_DIR/failing/$tool"
    chmod +x "$XDG_RUNTIME_DIR/failing/$tool"
    status=0
    message="$(PATH="$XDG_RUNTIME_DIR/failing:$PATH" app --list 2>&1)" || status=$?
    rm "$XDG_RUNTIME_DIR/failing/$tool"
}

# A wlr-randr that fails, as on a compositor without wlr-output-management, leaves only xrandr
check_xrandr_refused() {
    list_with_failing wlr-randr

    [[ $status -eq 1 && "$message" == *"X11 (xrandr): a Wayland session, where it only reaches XWayland"* \
        && "$message" == *"KDE Plasma (kscreen-doctor): KWin is not running"* ]] \
        || fail "with wlr-randr failing, --list gave $status: $message"
}

# With xrandr failing, the diagnosis shows that the stale wayland-0 did not become WAYLAND_DISPLAY
check_stale_wayland_ignored() {
    list_with_failing xrandr

    [[ $status -eq 1 && "$message" == *"Wayland (wlr-randr): WAYLAND_DISPLAY is not set"* ]] \
        || fail "with a stale wayland-0, --list gave $status: $message"
}

check_x11() {
    check_switch xrandr_shows
    check_stale_wayland_ignored
}

check_gnome() {
    check_switch display_config_shows

    # Mutter offers a scale only when the logical size stays large enough: 1280x720 has 1 alone
    app --apply 2560x1440@60.000 --temp
    check_scale display_config_scale
    check_whole_scales_only 2560x1440
}

# Mutter without fractional scaling, and Muffin, have whole scales only: --scale 1.75 on the current
# mode, of size $1, takes 2 and says so. The scale goes back to 1 first, so the 2 read after it
# comes from this switch and not from check_scale
check_whole_scales_only() {
    size="$1"
    app --scale 1 --temp
    scale="$(display_config_scale)" || fail "the compositor's tool did not give the scale"
    [[ "$scale" == 1.0 ]] || fail "--scale 1 left the scale at $scale"

    output="$(app --scale 1.75 --temp 2>&1)" || fail "--scale 1.75 failed: $output"

    [[ "$output" == *"has no scale 1.75 for $size, so it took 2,"* ]] || fail "--scale 1.75 gave: $output"
    scale="$(display_config_scale)" || fail "the compositor's tool did not give the scale"
    [[ "$scale" == 2.0 ]] || fail "--scale 1.75 left the scale at $scale"
}

# Muffin runs on X11, where a size the output does not list comes through xrandr, with no virtual
# monitor and no password, and Muffin then lists it
check_cinnamon() {
    check_switch display_config_shows

    app --size 2048x1536 --temp
    check_scale display_config_scale
    check_whole_scales_only 2048x1536
    check_custom_size display_config_shows
}

check_kde() {
    check_scale kscreen_scale
}

# Over SSH, DISPLAY=:0 is often exported on a Wayland desktop, where :0 is XWayland
check_exported_display_ignored() {
    listing="$(DISPLAY=:0 app --list 2>&1)" || fail "--list with DISPLAY=:0 failed: $listing"

    [[ "$listing" == "session: $(expected_backend)"* ]] || fail "with DISPLAY=:0, --list gave: $listing"
}

# --size of a size the output does not list adds it as a mode, with no virtual monitor and no
# password, and switches to it; compositor_shows says whether the compositor has a size current
check_custom_size() {
    compositor_shows="$1"
    output="$(app --size "$CUSTOM_SIZE" --temp 2>&1)" || fail "--size $CUSTOM_SIZE failed: $output"

    [[ "$output" == "Adding $CUSTOM_SIZE to "* ]] || fail "--size $CUSTOM_SIZE gave: $output"
    "$compositor_shows" "$CUSTOM_SIZE" || fail "the compositor does not show $CUSTOM_SIZE"
}

wlr_shows() {
    [[ "$(wlr_size)" == "$1" ]]
}

# wlroots lists only the modes an output offers, one on a headless output: --size gives it a custom
# one
check_sway() {
    check_scale wlr_scale
    check_custom_size wlr_shows
    check_xrandr_refused
    check_exported_display_ignored
}

stop() {
    jobs -p | xargs kill 2> /dev/null || true
    [[ ! -f "$XDG_RUNTIME_DIR/bus.pid" ]] || kill "$(cat "$XDG_RUNTIME_DIR/bus.pid")" 2> /dev/null || true
}

case "$SESSION" in
    x11 | gnome | cinnamon | kde | sway) ;;
    *) usage ;;
esac

inside_container || fail "run it in a container, as the header says: it changes the system"
[[ "$(id -u)" -ne 0 ]] || prepare_system

XDG_RUNTIME_DIR="$(mktemp -d)"
export XDG_RUNTIME_DIR
trap stop EXIT

"start_$SESSION"
wait_for_session
"check_$SESSION"
check_refuses_unknown_mode
echo "OK ($SESSION)"
