"""
Lists and switches the video modes of the current graphical session, in any environment:

  GNOME (Mutter)                       DBus org.gnome.Mutter.DisplayConfig
  Cinnamon (Muffin)                    DBus org.cinnamon.Muffin.DisplayConfig
  COSMIC (Pop!_OS)                     cosmic-randr
  wlroots (sway, labwc, Hyprland...)   wlr-randr
  KDE Plasma                           kscreen-doctor
  X11 (XFCE, MATE, i3...)              xrandr

survey() tries each backend in that order and takes the first that lists an output, so it does not
depend on the desktop name: wlr-randr also drives the other compositors with wlr-output-management
(Hyprland, niri, Wayfire...), and kscreen-doctor works on KDE under X11 or Wayland. In a Wayland
session an X11 tool only reaches XWayland, whose outputs the compositor ignores, so xrandr is left
out and kscreen-doctor has to talk Wayland. kscreen-doctor is only tried while a KWin of this user
runs: elsewhere it waits for its timeout, or drives X11 through libkscreen and takes an XFCE desktop
from xrandr. cosmic-randr and wlr-randr fail at once on KWin, so they go first. survey() also says
why each backend before the one it takes was left out.

Needs no GTK: GNOME uses only Gio, loaded when the backend is tested.

Applying a mode also sets the desktop scale (ModeChange) and keeps the output's rotation; on Mutter every
monitor also keeps its color mode (HDR), underscanning and RGB range. The default scale is
1.5 on dense tablet-like modes (the iPad Air 11" 2360x1640) and 1 on the others. XFCE scales
through its window scaling factor and Xft/DPI, Cinnamon through Muffin, Mutter's fork with the same
DisplayConfig; other X11 desktops keep their own. Mutter lists the scales each mode supports
(Mode.scales), only whole ones without fractional scaling, and takes the closest of them. On X11
(global-scale-required) every monitor takes the one scale, so a mode lists only the scales the
current modes of the other monitors support too.
"""

import contextlib
import json
import math
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, replace
from itertools import combinations
from pathlib import Path

from virtual_monitor import edid, session

KERNEL_COMMAND_LINE = Path("/proc/cmdline")
# The EDID install-edid.sh installs, and the one of the first versions
EDID_FILES = ("edid/virtual-monitor.bin", "edid/ultrawide.bin")
MUTTER = ("org.gnome.Mutter.DisplayConfig", "/org/gnome/Mutter/DisplayConfig", "org.gnome.Mutter.DisplayConfig")
MUFFIN = ("org.cinnamon.Muffin.DisplayConfig", "/org/cinnamon/Muffin/DisplayConfig", "org.cinnamon.Muffin.DisplayConfig")
# The temporary method of ApplyMonitorsConfig. The persistent one (2) makes GNOME Shell ask to keep
# the change and go back after 20 seconds without an answer, as over SSH with nobody at the screen
MUTTER_TEMPORARY = 1
# GetCurrentState's layout-mode: in the logical one a monitor takes its size divided by its scale;
# Mutter on X11 and without fractional scaling uses the physical one
MUTTER_LOGICAL_LAYOUT = 1
MUTTER_PHYSICAL_LAYOUT = 2
# Transforms that turn a monitor a quarter, flipped or not: its width and height swap
MUTTER_QUARTER_TURNS = (1, 3, 5, 7)
# The monitor properties of GetCurrentState that ApplyMonitorsConfig takes back, as (name in
# GetCurrentState, name in ApplyMonitorsConfig, D-Bus type). Mutter gives a monitor sent without one
# its default: underscanning off, the default color mode (HDR off) and an unknown RGB range; it
# reports is-underscanning only on a monitor that supports it, and refuses it on the others
MUTTER_MONITOR_PROPERTIES = (("is-underscanning", "underscanning", "b"), ("color-mode", "color-mode", "u"), ("rgb-range", "rgb-range", "u"))
MUTTER_PROPERTY_TYPES = {applied: signature for _reported, applied, signature in MUTTER_MONITOR_PROPERTIES}
# The D-Bus type of ApplyMonitorsConfig's monitors-for-lease: the (connector, vendor, product, serial)
# of each monitor
MUTTER_LEASE_TYPE = "a(ssss)"
# The D-Bus type of the layout-mode that ApplyMonitorsConfig takes
MUTTER_LAYOUT_MODE_TYPE = "u"
TABLET_SCALE = 1.5
TABLET_MINIMUM_HEIGHT = 1500
TABLET_MAXIMUM_ASPECT = 1.6
XFT_DPI_AT_1X = 96
# The XFCE daemon that applies the window factor and Xft/DPI; xfconf can be installed (and its settings
# stored) without it
XFCE_SETTINGS_DAEMON = "xfsettingsd"
PROCESSES = Path("/proc")
KWIN_PROCESSES = ("kwin_wayland", "kwin_x11")
# A tool may wait for a compositor that never answers it, as kscreen-doctor does on sway
COMMAND_TIMEOUT_SECONDS = 10
# Setting a mode can take longer: link training, several monitors
APPLY_TIMEOUT_SECONDS = 60


@dataclass(frozen=True)
class Mode:
    id: str
    width: int
    height: int
    refresh: float
    current: bool
    preferred: bool
    # The desktop scales the mode supports, as Mutter lists them; () when the backend takes any
    scales: tuple = ()
    # Mutter lists each mode of a monitor with a variable refresh rate (VRR) twice, at the same size and
    # rate: the copy has refresh-rate-mode "variable" and an id that ends in +vrr
    variable_rate: bool = False

    @property
    def size_and_rate(self):
        """(width, height, refresh)."""
        return self.width, self.height, self.refresh

    @property
    def identity(self):
        """(width, height, refresh, variable_rate), which tell one mode apart: KScreen numbers its modes
        by position, so after a new EDID the same id may name another mode; and the VRR copy of a Mutter
        mode has its size and rate."""
        return (*self.size_and_rate, self.variable_rate)

    def supported_scale(self, scale):
        """The scale the desktop takes for scale on this mode: the closest one it supports (Mutter without
        fractional scaling, as on X11, supports only whole ones); scale itself when the backend takes any."""
        return min(self.scales, key=lambda supported: abs(supported - scale), default=scale)


@dataclass(frozen=True)
class ModeChange:
    """What apply() sets on an output: the mode and the desktop scale."""

    connector: str
    mode_id: str
    scale: float = 1.0

    def __post_init__(self):
        if not valid_scale(self.scale):
            raise ValueError(f"The scale must be positive and finite: {self.scale:g}")


def valid_scale(scale):
    """Whether scale is one a desktop can take: positive and finite (NaN and infinity are neither, and
    json.loads reads them from NaN, Infinity and 1e999)."""
    return math.isfinite(scale) and scale > 0


def auto_scale(width, height):
    """Desktop scale for a mode: TABLET_SCALE when it is tall and at most 16:10, as on a tablet; 1 otherwise."""
    if height < TABLET_MINIMUM_HEIGHT or width > height * TABLET_MAXIMUM_ASPECT:
        return 1.0

    return TABLET_SCALE


class DisplayError(RuntimeError):
    """A display tool is missing or refused the command; the message says what it printed."""


def command_message(error):
    """First line the failed command printed, or its exit status when it printed nothing."""
    lines = (error.stderr or error.stdout).strip().splitlines()
    if not lines:
        return f"exit status {error.returncode}"

    return lines[0]


def run(command, environment=None, timeout=None):
    """What command prints; environment None keeps the one of the app, timeout None is COMMAND_TIMEOUT_SECONDS."""
    seconds = timeout or COMMAND_TIMEOUT_SECONDS
    try:
        return subprocess.run(command, capture_output=True, text=True, check=True, timeout=seconds, env=environment).stdout
    except FileNotFoundError:
        raise DisplayError(f"{command[0]} is not installed") from None
    except subprocess.TimeoutExpired:
        raise DisplayError(f"{command[0]} did not answer in {seconds} seconds") from None
    except subprocess.CalledProcessError as error:
        raise DisplayError(f"{' '.join(command[:2])}: {command_message(error)}") from None


def missing_variable(name):
    """Why a backend cannot run without the environment variable name; "" when it is set."""
    if os.environ.get(name):
        return ""

    return f"{name} is not set"


def wayland_session():
    """True when WAYLAND_DISPLAY names a socket a compositor listens on; a variable inherited from an
    earlier session may name one that is gone."""
    name = os.environ.get("WAYLAND_DISPLAY")
    folder = os.environ.get("XDG_RUNTIME_DIR")
    return bool(name and folder) and session.accepts_connection(Path(folder) / name)


def kscreen_environment():
    """In a Wayland session kscreen-doctor talks Wayland. Qt picks xcb without its Wayland plugin, with
    QT_QPA_PLATFORM=xcb exported or with XDG_SESSION_TYPE=x11, and kscreen-doctor would then change
    XWayland's outputs, not KWin's; forced, a missing plugin makes it fail, and the backend is left
    out. None keeps the environment of the app."""
    if not wayland_session():
        return None

    return {**os.environ, "QT_QPA_PLATFORM": "wayland"}


def missing_tool(tool):
    if shutil.which(tool) is not None:
        return ""

    return f"{tool} is not installed"


def normalize(connector):
    """HDMI-A-1 (kernel) and HDMI-1 (Mutter, the X11 modesetting driver) are the same output. Other
    X11 drivers name it otherwise (HDMI-A-0, HDMI1), which only the EDID tells apart."""
    return re.sub(r"-A-", "-", connector or "")


def start_xrandr_output(outputs, unknown, header):
    """Mode list of an output, registered in outputs when connected, in unknown when its driver cannot
    tell (unknown connection); None for a disconnected one, so that its modes go to no output."""
    destination = {"connected": outputs, "unknown connection": unknown}.get(header.group(2))
    if destination is None:
        return None

    modes = []
    destination[header.group(1)] = modes
    return modes


def parse_xrandr_rates(tokens):
    """[rate, flags] pairs; xrandr may print the flags apart from the rate ("60.00 +")."""
    rates = []
    for token in tokens:
        found = re.match(r"^(\d+(?:\.\d+)?)?([*+]*)$", token)
        if not found:
            continue

        rate, flags = found.groups()
        if rate:
            rates.append([rate, ""])

        if rates:
            rates[-1][1] += flags

    return rates


def parse_xrandr(text):
    """Connected outputs, then those of unknown connection that show a mode (some VGA drivers)."""
    outputs = {}
    unknown = {}
    modes = None
    for line in text.splitlines():
        modes = read_xrandr_line(outputs, unknown, modes, line)

    for name, unknown_modes in unknown.items():
        if any(mode.current for mode in unknown_modes):
            outputs[name] = unknown_modes

    return outputs


def read_xrandr_line(outputs, unknown, modes, line):
    """Adds what one line of xrandr says; returns the mode list later lines go to."""
    header = re.match(r"^(\S+) (connected|disconnected|unknown connection)", line)
    if header:
        return start_xrandr_output(outputs, unknown, header)

    row = re.match(r"^\s+(\d+)x(\d+)(i?)\s+(.*)$", line)
    if not row or modes is None or row.group(3):
        return modes

    width, height = int(row.group(1)), int(row.group(2))
    for rate, flags in parse_xrandr_rates(row.group(4).split()):
        modes.append(Mode(f"{width}x{height}@{rate}", width, height, float(rate), "*" in flags, "+" in flags))

    return modes


def parse_xrandr_edids(text):
    """{output: EDID} from `xrandr --verbose`, which prints the EDID of an output under it, after a
    line "EDID:", in hex lines of 16 bytes."""
    edids = {}
    for section in re.split(r"^(?=\S)", text, flags=re.MULTILINE):
        found = re.search(r"^[ \t]+EDID:[ \t]*\n((?:[ \t]+[0-9a-f]+\n)+)", section, re.MULTILINE)
        if found:
            edids[section.split()[0]] = bytes.fromhex(found.group(1))

    return edids


def parse_wlr(text):
    """Outputs of `wlr-randr`. Its text is the same in every version, and --json only came in 0.4
    (Debian 12 and Ubuntu 24.04 have older ones): a line `NAME "description"` starts an output, and
    its modes are lines like `    1920x1080 px, 60.000000 Hz (preferred, current)`, with no rate on a
    headless output."""
    outputs = {}
    modes = None
    for line in text.splitlines():
        modes = read_wlr_line(outputs, modes, line)

    return outputs


def read_wlr_line(outputs, modes, line):
    """Adds what one line of wlr-randr says; returns the mode list later lines go to."""
    header = re.match(r'^(\S+) "', line)
    if header:
        return start_wlr_output(outputs, header)

    if line.strip() == "Enabled: no":
        drop_wlr_output(outputs, modes)

    row = re.match(r"^\s+(\d+)x(\d+) px(?:, (\d+(?:\.\d+)?) Hz)?(.*)$", line)
    if not row or modes is None:
        return modes

    width, height = int(row.group(1)), int(row.group(2))
    refresh = float(row.group(3) or 0)
    flags = row.group(4)
    modes.append(Mode(f"{width}x{height}@{refresh:.3f}", width, height, refresh, "current" in flags, "preferred" in flags))
    return modes


def drop_wlr_output(outputs, modes):
    """Leaves out the output of modes, which is off: a mode set on it would not turn it on."""
    for name in [name for name, listed in outputs.items() if listed is modes]:
        del outputs[name]


def start_wlr_output(outputs, header):
    """Mode list of an output, registered in outputs."""
    modes = []
    outputs[header.group(1)] = modes
    return modes


def parse_kscreen(text):
    outputs = {}
    for output in json.loads(text).get("outputs", []):
        if not output.get("connected"):
            continue

        # A mode set on an output that is off does not turn it on, and kscreen-doctor still ends with 0
        if output.get("enabled") is False:
            continue

        current = str(output.get("currentModeId"))
        preferred = str((output.get("preferredModes") or [None])[0])
        modes = []
        for mode in output.get("modes", []):
            size = mode["size"]
            mode_id = str(mode["id"])
            modes.append(
                Mode(
                    mode_id,
                    size["width"],
                    size["height"],
                    float(mode["refreshRate"]),
                    mode_id == current,
                    mode_id == preferred,
                )
            )

        outputs[output["name"]] = modes

    return outputs


def parse_cosmic(text):
    """Enabled outputs of `cosmic-randr list --kdl`; mode lines are "mode WIDTH HEIGHT MILLIHERTZ [flags]"."""
    outputs = {}
    modes = None
    for line in text.splitlines():
        modes = read_cosmic_line(outputs, modes, line)

    return outputs


def read_cosmic_line(outputs, modes, line):
    """Adds what one line of cosmic-randr says; returns the mode list later lines go to."""
    header = re.match(r'^output "([^"]+)" enabled=#(true|false)', line)
    if header:
        return start_cosmic_output(outputs, header)

    row = re.match(r"^\s+mode (\d+) (\d+) (\d+)(.*)$", line)
    if not row or modes is None:
        return modes

    width, height, refresh = int(row.group(1)), int(row.group(2)), int(row.group(3)) / 1000
    flags = row.group(4)
    modes.append(
        Mode(f"{width}x{height}@{refresh:.3f}", width, height, refresh, "current=#true" in flags, "preferred=#true" in flags)
    )

    return modes


def start_cosmic_output(outputs, header):
    """Mode list of an enabled output, registered in outputs; None for a disabled one."""
    if header.group(2) != "true":
        return None

    modes = []
    outputs[header.group(1)] = modes
    return modes


def parse_mutter(monitors):
    """Monitors from GetCurrentState: ((connector, ...), [(id, width, height, refresh, scale, scales, properties)], ...).
    Interlaced modes are left out, as xrandr's are: 1080i60 has the size and rate of 1080p60. The VRR
    copy of a mode stays, as its own mode (Mode.variable_rate): it may be the current one."""
    outputs = {}
    for monitor in monitors:
        modes = []
        for mode_id, width, height, refresh, _scale, scales, properties in monitor[1]:
            if properties.get("is-interlaced"):
                continue

            current, preferred = bool(properties.get("is-current")), bool(properties.get("is-preferred"))
            variable_rate = properties.get("refresh-rate-mode") == "variable"
            modes.append(Mode(mode_id, width, height, refresh, current, preferred, tuple(scales), variable_rate))

        outputs[monitor[0][0]] = modes

    return outputs


def current_scales(monitors):
    """{connector: scales of its current mode} of the monitors from GetCurrentState that are on (a
    monitor that is off has no current mode), read from monitors because parse_mutter leaves out the
    interlaced modes, which may be current (a TV at 1080i)."""
    return {monitor[0][0]: mode[5] for monitor in monitors for mode in monitor[1] if mode[6].get("is-current")}


def common_scales(mode, others):
    """mode with only the scales that every tuple of scales in others has too."""
    return replace(mode, scales=tuple(scale for scale in mode.scales if all(scale in scales for scales in others)))


def global_scales(outputs, current):
    """outputs with, on each mode, only the scales that the current mode of every other monitor that is
    on supports too (current, from current_scales): with global-scale-required (X11) Mutter gives every
    logical monitor the one scale and checks it against the mode of each monitor ("Scale 2 not valid for
    resolution 1366x768"). Each list keeps 1, which Mutter lists on every mode."""
    shared = {}
    for connector, modes in outputs.items():
        others = [scales for other, scales in current.items() if other != connector]
        shared[connector] = [common_scales(mode, others) for mode in modes]

    return shared


def mutter_outputs(monitors, properties):
    """parse_mutter with the scales Mutter takes on each mode: global_scales with global-scale-required,
    else the scales the mode itself supports."""
    outputs = parse_mutter(monitors)
    if not properties.get("global-scale-required"):
        return outputs

    return global_scales(outputs, current_scales(monitors))


def mutter_scale(outputs, change):
    """The scale Mutter takes on the mode of change closest to change.scale, from mutter_outputs; Mutter
    refuses any other. 1 when the connector does not list the mode."""
    modes = [mode for mode in outputs.get(change.connector, []) if mode.id == change.mode_id]
    return next((mode.supported_scale(change.scale) for mode in modes), 1.0)


def holds(members, connector):
    return any(member[0] == connector for member in members)


def logical_scale(members, change, own_scale):
    """The logical monitor of the changed connector gets the new scale; the others keep their own."""
    if holds(members, change.connector):
        return change.scale

    return own_scale


def mode_size(monitors, connector, mode_id):
    """(width, height) of mode_id on connector; (0, 0) when the connector does not list it."""
    sizes = [(mode[1], mode[2]) for monitor in monitors if monitor[0][0] == connector for mode in monitor[1] if mode[0] == mode_id]
    return next(iter(sizes), (0, 0))


def layout_size(size, scale, transform, layout_mode):
    """The (width, height) a logical monitor showing a mode of size takes in the layout."""
    width, height = size
    if transform in MUTTER_QUARTER_TURNS:
        width, height = height, width

    if layout_mode != MUTTER_LOGICAL_LAYOUT:
        return width, height

    return round(width / scale), round(height / scale)


@dataclass(frozen=True)
class Area:
    """Where a logical monitor was before the change, and how much it grows: only the changed one does."""

    left: int
    top: int
    width: int
    height: int
    wider: int = 0
    taller: int = 0

    @property
    def right(self):
        return self.left + self.width

    @property
    def bottom(self):
        return self.top + self.height


def overlaps(first_start, first_end, second_start, second_end):
    """Whether two spans share more than a point."""
    return first_start < second_end and second_start < first_end


def beside(first, second):
    """Whether second stands right next to first, on its left or its right."""
    return second.left == first.right or first.left == second.right


def touches(first, second):
    """Whether two areas share a stretch of an edge, as Mutter wants of neighbours: a corner is not enough."""
    above_or_below = second.top == first.bottom or first.top == second.bottom
    side_by_side = beside(first, second) and overlaps(first.top, first.bottom, second.top, second.bottom)
    stacked = above_or_below and overlaps(first.left, first.right, second.left, second.right)
    return side_by_side or stacked


def overlapping(first, second):
    """Whether two areas share more than an edge, which Mutter refuses."""
    return overlaps(first.left, first.right, second.left, second.right) and overlaps(first.top, first.bottom, second.top, second.bottom)


def connected(areas):
    """Whether every area is reached from the first through edges they share (touches)."""
    reached = {0}
    # each pass reaches one more area at least, until none is left: one pass per area is enough
    for _area in areas:
        reached |= {index for index, area in enumerate(areas) if any(touches(areas[known], area) for known in reached)}

    return len(reached) == len(areas)


def valid(areas):
    """Whether Mutter takes the areas as a layout: it starts at (0, 0) ("positions are offset"), no
    two overlap, and each one is connected to the others along edges ("not adjacent")."""
    starts = min(area.left for area in areas) == 0 and min(area.top for area in areas) == 0
    apart = not any(overlapping(first, second) for first, second in combinations(areas, 2))
    return starts and apart and connected(areas)


def moved(area, shift):
    """area moved by shift, (left, top), in the size it grew to."""
    left, top = shift
    return Area(area.left + left, area.top + top, area.width + area.wider, area.height + area.taller)


def gained(position, edge, distance):
    """distance for a monitor at or past edge, on the side where the one it touches grew; 0 otherwise."""
    if position < edge:
        return 0

    return distance


def slide(start, length, edge_start, edge_end):
    """How far a span of length at start moves along an edge from edge_start to edge_end to share a
    stretch of it: 0 when it does already, else the least that makes the stretch as long as it can be,
    which lines up the tops (or left sides) when the span is the longer one, and the ends otherwise."""
    if overlaps(start, start + length, edge_start, edge_end):
        return 0

    return max(edge_end - length, edge_start) - start


def slid(parent, child):
    """(left, top) child, moved next to parent, slides along the edge they share to touch parent
    again: a parent that got smaller may end before child starts."""
    if beside(parent, child):
        return 0, slide(child.top, child.height, parent.top, parent.bottom)

    return slide(child.left, child.width, parent.left, parent.right), 0


def attached_shift(parent, parent_shift, child):
    """How far child moves, attached to parent: as far as parent, plus the width parent gained when
    child is on its right and the height when below, plus the slide that keeps them touching."""
    left, top = parent_shift
    left += gained(child.left, parent.right, parent.wider)
    top += gained(child.top, parent.bottom, parent.taller)
    slide_left, slide_top = slid(moved(parent, parent_shift), moved(child, (left, top)))
    return left + slide_left, top + slide_top


def attach(areas, shifts, parent):
    """Gives each area that touches areas[parent] and has no shift yet the one it takes from parent;
    returns their positions."""
    found = [index for index, area in enumerate(areas) if index not in shifts and touches(areas[parent], area)]
    for index in found:
        shifts[index] = attached_shift(areas[parent], shifts[parent], areas[index])

    return found


def layout_shifts(areas, changed):
    """{index: (left, top)} of how far each area moves, for the areas reached from the changed one,
    which stays. The shift spreads from it through the areas that touch: each one keeps touching the
    area it reached first, nearest the changed one first, so none is left touching the others only at
    a corner, and slides along it when it got smaller (attached_shift). An area apart from the
    changed one's is not reached."""
    shifts = {changed: (0, 0)}
    reached = [changed]
    # reached grows while the loop runs: each area reached is a parent in turn
    for parent in reached:
        reached.extend(attach(areas, shifts, parent))

    return shifts


def row(areas):
    """(left, top) of each area in its new size, in the order of areas, standing in one row from left
    to right in the order of their left sides, tops at 0: a layout Mutter always takes."""
    lefts = {}
    right = 0
    for index in sorted(range(len(areas)), key=lambda each: areas[each].left):
        lefts[index] = right
        right += areas[index].width + areas[index].wider

    return [(lefts[index], 0) for index in range(len(areas))]


def layout_positions(areas, changed):
    """(left, top) of each area in its new size, in the order of areas: moved by layout_shifts when
    that reaches every area and Mutter takes the result, which a change may still leave overlapping,
    else in one row."""
    shifts = layout_shifts(areas, changed)
    placed = [moved(areas[index], shifts[index]) for index in sorted(shifts)]
    if len(placed) == len(areas) and valid(placed):
        return [(area.left, area.top) for area in placed]

    return row(areas)


def current_modes(monitors):
    mode_of = {}
    for monitor in monitors:
        mode_of[monitor[0][0]] = next((mode[0] for mode in monitor[1] if mode[6].get("is-current")), None)

    return mode_of


def monitor_settings(monitors):
    """{connector: its monitor properties that ApplyMonitorsConfig takes back, under the names it takes}
    of the monitors from GetCurrentState, so that a switch keeps HDR, underscanning and the RGB range."""
    settings = {}
    for monitor in monitors:
        properties = monitor[2]
        kept = [(applied, reported) for reported, applied, _signature in MUTTER_MONITOR_PROPERTIES if reported in properties]
        settings[monitor[0][0]] = {applied: properties[reported] for applied, reported in kept}

    return settings


def kept_monitors(logical, mode_of, settings):
    """(logical monitor, its members with their modes and settings) of each logical monitor with a
    monitor that has a mode; the others leave the layout."""
    kept = []
    for item in logical:
        members = [(monitor[0], mode_of[monitor[0]], settings[monitor[0]]) for monitor in item[5] if mode_of.get(monitor[0])]
        kept.append((item, members))

    return [(item, members) for item, members in kept if members]


def arranged(kept, change, positions):
    """The kept logical monitors at positions, with the new scale on the changed one."""
    layout = []
    for (item, members), (left, top) in zip(kept, positions):
        own_scale, own_transform, primary = item[2:5]
        layout.append((left, top, logical_scale(members, change, own_scale), own_transform, primary, members))

    return layout


def logical_area(monitors, item, connector, modes, layout_mode):
    """Where the logical monitor item stands, showing connector in its mode in modes ({connector: mode id})."""
    left, top, scale, transform = item[:4]
    width, height = layout_size(mode_size(monitors, connector, modes.get(connector)), scale, transform, layout_mode)
    return Area(left, top, width, height)


def grown(monitors, item, change, old_modes, layout_mode):
    """The old area of item, the logical monitor of the changed connector, with the size its new mode
    and scale add or take away."""
    old = logical_area(monitors, item, change.connector, old_modes, layout_mode)
    width, height = layout_size(mode_size(monitors, change.connector, change.mode_id), change.scale, item[3], layout_mode)
    return replace(old, wider=width - old.width, taller=height - old.height)


def added_layout(monitors, kept, areas, change, layout_mode, settings):
    """The layout with the connector that was off added last, at change.scale: alone, at (0, 0) as the
    primary; else right of the logical monitor whose right edge is the rightmost, at its top, so that
    they share an edge (at the top of the layout it may touch the others only at a corner, which
    Mutter refuses), through the same check and one-row fallback as a change (layout_positions)."""
    members = [(change.connector, change.mode_id, settings[change.connector])]
    if not kept:
        return [(0, 0, change.scale, 0, True, members)]

    edge = max(areas, key=lambda area: area.right)
    item = (edge.right, edge.top, change.scale, 0, False)
    area = logical_area(monitors, item, change.connector, {change.connector: change.mode_id}, layout_mode)
    positions = layout_positions([*areas, area], len(kept))
    return arranged([*kept, (item, members)], change, positions)


def mutter_layout(monitors, logical, change, layout_mode):
    """Builds the logical monitors for ApplyMonitorsConfig, changing only the mode and the scale of the
    connector to change.scale, one Mutter takes (mutter_scale). Mutter refuses monitors that overlap,
    and one that touches no other along an edge ("not adjacent"): the others move with the size the
    changed monitor gained or lost (layout_shifts), or stand in one row when that still leaves an
    overlap (layout_positions), and a connector that was off goes on the right (added_layout). Every
    monitor, the changed one too, keeps its properties (monitor_settings)."""
    old_modes = current_modes(monitors)
    mode_of = {**old_modes, change.connector: change.mode_id}
    settings = monitor_settings(monitors)
    kept = kept_monitors(logical, mode_of, settings)
    areas = [logical_area(monitors, item, members[0][0], old_modes, layout_mode) for item, members in kept]

    target = next((index for index, (_item, members) in enumerate(kept) if holds(members, change.connector)), None)
    if target is None:
        return added_layout(monitors, kept, areas, change, layout_mode, settings)

    areas[target] = grown(monitors, kept[target][0], change, old_modes, layout_mode)
    return arranged(kept, change, layout_positions(areas, target))


def variant_member(member, variant):
    """A monitor of the layout with its properties wrapped by variant (GLib.Variant) in their D-Bus
    types: ApplyMonitorsConfig's a{sv} takes only variants."""
    connector, mode_id, properties = member
    return connector, mode_id, {name: variant(MUTTER_PROPERTY_TYPES[name], value) for name, value in properties.items()}


def variant_layout(layout, variant):
    """The layout with the properties of every monitor wrapped by variant_member."""
    return [(*item[:5], [variant_member(member, variant) for member in item[5]]) for item in layout]


def monitors_for_lease(monitors, layout):
    """(connector, vendor, product, serial) of each monitor from GetCurrentState that is for lease (a VR
    headset that an application leases through DRM) and stays off in layout. Mutter keeps a monitor for
    lease only when ApplyMonitorsConfig lists it in monitors-for-lease, as its own configurations carry
    such monitors forward; and it refuses one that is for lease and shown, so a monitor the layout turns
    on leaves the list."""
    shown = [member[0] for item in layout for member in item[5]]
    return [monitor[0] for monitor in monitors if monitor[2].get("is-for-lease") and monitor[0][0] not in shown]


def global_properties(monitors, layout, reported, variant):
    """The properties of ApplyMonitorsConfig, wrapped by variant: monitors-for-lease when a monitor is
    for lease (monitors_for_lease), as Mutter reads its absence as none; and the layout-mode of
    reported, the properties of GetCurrentState, where it says supports-changing-layout-mode. Without
    layout-mode Mutter lays the monitors out in its default mode, the logical one on Wayland, though
    it may run the physical one from monitors.xml, and mutter_layout places them in the mode in use;
    where the mode cannot change, Mutter refuses layout-mode ("Can't set layout mode")."""
    properties = {}
    leased = monitors_for_lease(monitors, layout)
    if leased:
        properties["monitors-for-lease"] = variant(MUTTER_LEASE_TYPE, leased)

    if reported.get("supports-changing-layout-mode"):
        properties["layout-mode"] = variant(MUTTER_LAYOUT_MODE_TYPE, reported["layout-mode"])

    return properties


def uniform_scale(layout, scale):
    """The layout with scale, that of the changed monitor, on every one: Mutter on X11 sets
    global-scale-required and refuses logical monitors of different scales."""
    return [(left, top, scale, *rest) for left, top, _scale, *rest in layout]


def process(folder):
    """(user id, program name) of the process in a /proc folder; None when it has ended. The name is
    that of argv[0], not comm: NixOS runs KWin and xfsettingsd through a wrapper, whose comm is
    .kwin_wayland-w, and the wrapper keeps argv[0]."""
    with contextlib.suppress(OSError):
        program = (folder / "cmdline").read_bytes().split(b"\0")[0]
        return real_user(folder), Path(os.fsdecode(program)).name


def real_user(folder):
    """The real user id of the process in a /proc folder, the first number of the Uid line of its
    status. The owner of the folder is not it: kwin_wayland has file capabilities (cap_sys_nice) on
    Debian, Fedora and Arch, which make its process not dumpable, and the kernel then gives the
    folder to root. The status file stays readable by everyone."""
    status = (folder / "status").read_text()
    line = next(line for line in status.splitlines() if line.startswith("Uid:"))
    return int(line.split()[1])


def running(*names):
    """Whether a process of this user with one of these command names runs (Linux /proc)."""
    wanted = [(os.getuid(), name) for name in names]
    return any(process(folder) in wanted for folder in PROCESSES.glob("[0-9]*"))


def xfce_scaling(scale):
    """The (Gdk/WindowScalingFactor, Xft/DPI) that make XFCE's GTK apps take scale. GTK draws the whole
    window at the factor, a whole number, and the text at the DPI over 96 on top of it (xfsettingsd
    passes Xft/DPI on as it is), so the factor takes the whole part of scale, at least 1, and the DPI
    the rest: factor 2 and DPI 144 would draw the text at 3x."""
    factor = max(1, math.floor(scale))
    return factor, round(XFT_DPI_AT_1X * scale / factor)


def set_xfce_setting(name, value):
    run(["xfconf-query", "-c", "xsettings", "-p", name, "-n", "-t", "int", "-s", str(value)], timeout=APPLY_TIMEOUT_SECONDS)


def set_xfce_scale(scale):
    """Sets the window factor and the DPI of xfce_scaling(scale). Elsewhere (i3 or MATE with xfconf
    installed) nothing applies the settings, and xfconf-query may fail with no session bus."""
    if not running(XFCE_SETTINGS_DAEMON) or shutil.which("xfconf-query") is None:
        return

    factor, dpi = xfce_scaling(scale)
    set_xfce_setting("/Gdk/WindowScalingFactor", factor)
    set_xfce_setting("/Xft/DPI", dpi)


def nearest_rate(modes, identity):
    """The mode of modes with the size of identity (a Mode.identity) and the rate closest to its rate,
    of the same kind, fixed or variable, when Mutter lists both; None when none has the size. Two
    backends give the same mode different rates (59.973 in KScreen, 59.97 in xrandr), and a new EDID
    may keep a size at another rate."""
    width, height, refresh, variable_rate = identity
    same_size = [mode for mode in modes if (mode.width, mode.height) == (width, height)]
    return min(same_size, key=lambda mode: (abs(mode.refresh - refresh), mode.variable_rate != variable_rate), default=None)


class Backend:
    """Base of the backends: each one has name, requirement(), outputs() and apply(change)."""

    # Whether add_mode gives an output a mode it does not list, with no new EDID
    adds_modes = False

    def connectors(self):
        return list(self.outputs())

    def edid_connectors(self):
        """The outputs that show the virtual monitor's EDID; [] when the backend cannot read EDIDs.
        Wayland compositors name outputs as the kernel does, so name matching does there."""
        return []

    def modes(self, connector):
        return self.outputs().get(connector, [])

    def find_mode(self, connector, mode_id):
        """The mode mode_id of the output, or None when the output does not list it."""
        return next((mode for mode in self.modes(connector) if mode.id == mode_id), None)

    def find_listed(self, connector, identity):
        """The listed mode of this Mode.identity, under the id the output gives it now; None when there
        is none."""
        return next((mode for mode in self.modes(connector) if mode.identity == identity), None)


def xrandr_mode_line(timing):
    """The clock and timings that xrandr --newmode takes for timing (an edid.Timing), laid out as the
    virtual monitor's EDID lays out its modes."""
    horizontal_sync = timing.width + edid.HORIZONTAL_FRONT_PORCH
    vertical_sync = timing.height + edid.VERTICAL_FRONT_PORCH
    numbers = [
        timing.clock_khz / 1000,
        timing.width,
        horizontal_sync,
        horizontal_sync + edid.HORIZONTAL_SYNC_WIDTH,
        timing.horizontal_total,
        timing.height,
        vertical_sync,
        vertical_sync + edid.VERTICAL_SYNC_WIDTH,
        timing.vertical_total,
    ]
    return [*(f"{number:g}" for number in numbers), "+hsync", "+vsync"]


def xrandr_add_mode(connector, timing):
    """Gives connector a mode of timing (an edid.Timing), named WIDTHxHEIGHT as xrandr names the modes
    it lists. The X server refuses a second mode of a name it has, as the one an earlier --size made
    in this session: --addmode then attaches that one. The mode lasts until the X server ends."""
    name = f"{timing.width}x{timing.height}"
    with contextlib.suppress(DisplayError):
        run(["xrandr", "--newmode", name, *xrandr_mode_line(timing)])

    run(["xrandr", "--addmode", connector, name])


class XrandrBackend(Backend):
    name = "X11 (xrandr)"
    adds_modes = True

    @staticmethod
    def requirement():
        """Why the backend cannot run here; "" when it can. In a Wayland session xrandr only reaches XWayland."""
        if wayland_session():
            return "a Wayland session, where it only reaches XWayland"

        return missing_variable("DISPLAY") or missing_tool("xrandr")

    def outputs(self):
        """Connected outputs, without the XWAYLAND ones that an older XWayland names so: the compositor
        ignores modes set on them. A newer XWayland names its outputs after the compositor's, which only
        wayland_session() tells apart."""
        outputs = parse_xrandr(run(["xrandr", "--query"]))
        real = {name: modes for name, modes in outputs.items() if not name.startswith("XWAYLAND")}
        if outputs and not real:
            raise DisplayError("only XWayland outputs, which xrandr cannot change")

        return real

    def edid_connectors(self):
        edids = parse_xrandr_edids(run(["xrandr", "--verbose"]))
        return [name for name, data in edids.items() if edid.is_virtual_monitor(data)]

    def apply(self, change):
        size, rate = change.mode_id.split("@")
        run(["xrandr", "--output", change.connector, "--mode", size, "--rate", rate], timeout=APPLY_TIMEOUT_SECONDS)
        set_xfce_scale(change.scale)

    def add_mode(self, connector, timing):
        xrandr_add_mode(connector, timing)


def wlr_mode(mode_id):
    """The --mode of wlr-randr; a headless output's mode has no refresh rate, which wlr-randr refuses."""
    size, refresh = mode_id.split("@")
    if float(refresh) == 0:
        return size

    return f"{mode_id}Hz"


def wlr_custom_mode(timing):
    """The --custom-mode of wlr-randr for timing (an edid.Timing), which wlroots takes to a thousandth
    of a hertz."""
    return f"{timing.width}x{timing.height}@{timing.refresh:.3f}Hz"


class WlrBackend(Backend):
    name = "Wayland (wlr-randr)"
    adds_modes = True

    @staticmethod
    def requirement():
        return missing_variable("WAYLAND_DISPLAY") or missing_tool("wlr-randr")

    def outputs(self):
        return parse_wlr(run(["wlr-randr"]))

    def add_mode(self, connector, timing):
        """Sets a mode of timing (an edid.Timing) on connector: wlroots lists only the modes the output
        offers, so a custom one comes in at once, and wlr-randr then lists it as the current mode until
        another one takes its place. Switching to it with --mode keeps it: wlroots takes that mode,
        which it made, as the custom one it has."""
        run(["wlr-randr", "--output", connector, "--custom-mode", wlr_custom_mode(timing)], timeout=APPLY_TIMEOUT_SECONDS)

    def apply(self, change):
        run(
            [
                "wlr-randr",
                "--output",
                change.connector,
                "--mode",
                wlr_mode(change.mode_id),
                "--scale",
                f"{change.scale:g}",
            ],
            timeout=APPLY_TIMEOUT_SECONDS,
        )


class KScreenBackend(Backend):
    name = "KDE Plasma (kscreen-doctor)"

    @staticmethod
    def requirement():
        """kscreen-doctor also works without Plasma, through libkscreen's XRandR backend, and would then
        take an XFCE desktop from xrandr and its DPI; with no KWin it waits for its timeout."""
        if not running(*KWIN_PROCESSES):
            return "KWin is not running"

        return missing_tool("kscreen-doctor")

    def outputs(self):
        return parse_kscreen(run(["kscreen-doctor", "-j"], kscreen_environment()))

    def edid_connectors(self):
        """Under kwin_x11, kscreen-doctor names the outputs as XRandR does, which the X11 driver names
        otherwise than the kernel (HDMI-A-0, HDMI1): xrandr reads their EDIDs there. Under KWin Wayland
        the names are the kernel's; xrandr would only reach XWayland. xrandr also sees an output that
        KScreen leaves out because it is off, which virtual_connectors drops, and a failing xrandr
        leaves the name matching there."""
        if XrandrBackend.requirement():
            return []

        return XrandrBackend().edid_connectors()

    def apply(self, change):
        output = f"output.{change.connector}"
        run(
            [
                "kscreen-doctor",
                f"{output}.mode.{change.mode_id}",
                f"{output}.scale.{change.scale:g}",
            ],
            kscreen_environment(),
            APPLY_TIMEOUT_SECONDS,
        )


class CosmicBackend(Backend):
    name = "COSMIC (cosmic-randr)"

    @staticmethod
    def requirement():
        return missing_variable("WAYLAND_DISPLAY") or missing_tool("cosmic-randr")

    def outputs(self):
        return parse_cosmic(run(["cosmic-randr", "list", "--kdl"]))

    def apply(self, change):
        size, rate = change.mode_id.split("@")
        width, height = size.split("x")
        run(
            [
                "cosmic-randr",
                "mode",
                change.connector,
                width,
                height,
                "--refresh",
                rate,
                "--scale",
                f"{change.scale:g}",
            ],
            timeout=APPLY_TIMEOUT_SECONDS,
        )


def mutter_proxy(service, auto_start):
    """The proxy of DisplayConfig at service, a (bus name, object path, interface) as MUTTER."""
    from gi.repository import Gio

    flags = Gio.DBusProxyFlags.DO_NOT_AUTO_START
    if auto_start:
        flags = Gio.DBusProxyFlags.NONE

    return Gio.DBusProxy.new_for_bus_sync(Gio.BusType.SESSION, flags, None, *service, None)


class MutterBackend(Backend):
    name = "GNOME (Mutter)"
    # Where its DisplayConfig is, and what it means when nothing owns that name
    service = MUTTER
    absent = "GNOME Shell is not running"

    def __init__(self):
        self.proxy = mutter_proxy(self.service, auto_start=True)

    @classmethod
    def requirement(cls):
        try:
            owner = mutter_proxy(cls.service, auto_start=False).get_name_owner()
        except Exception as error:  # no gi, no session bus
            return f"no session bus ({error})"

        if owner is None:
            return cls.absent

        return ""

    def state(self):
        """(serial, monitors, logical monitors, properties) of GetCurrentState."""
        from gi.repository import Gio

        return self.proxy.call_sync("GetCurrentState", None, Gio.DBusCallFlags.NONE, -1, None).unpack()

    def outputs(self):
        _serial, monitors, _logical, properties = self.state()
        return mutter_outputs(monitors, properties)

    def edid_connectors(self):
        """Mutter gives each monitor (connector, vendor, product, serial), the vendor being the
        manufacturer in its EDID; on X11 the connector is the driver's name."""
        return [monitor[0][0] for monitor in self.state()[1] if monitor[0][1] == edid.MANUFACTURER]

    def apply(self, change):
        from gi.repository import Gio, GLib

        serial, monitors, logical, properties = self.state()
        change = replace(change, scale=mutter_scale(mutter_outputs(monitors, properties), change))

        layout = mutter_layout(monitors, logical, change, properties.get("layout-mode", MUTTER_PHYSICAL_LAYOUT))
        if properties.get("global-scale-required"):
            layout = uniform_scale(layout, change.scale)

        applied = (serial, MUTTER_TEMPORARY, variant_layout(layout, GLib.Variant), global_properties(monitors, layout, properties, GLib.Variant))
        arguments = GLib.Variant("(uua(iiduba(ssa{sv}))a{sv})", applied)
        self.proxy.call_sync("ApplyMonitorsConfig", arguments, Gio.DBusCallFlags.NONE, -1, None)


class CinnamonBackend(MutterBackend):
    """Cinnamon's Muffin, a fork of Mutter, keeps Mutter's DisplayConfig under its own name: the only
    way to set Cinnamon's scale, which xrandr cannot. Muffin runs on X11, where xrandr gives an output a
    mode it lacks, and Muffin then lists it."""

    name = "Cinnamon (Muffin)"
    service = MUFFIN
    absent = "Cinnamon is not running"
    adds_modes = True

    def add_mode(self, connector, timing):
        xrandr_add_mode(connector, timing)


BACKENDS = (MutterBackend, CinnamonBackend, CosmicBackend, WlrBackend, KScreenBackend, XrandrBackend)


def probe(backend_class):
    """(backend, None) when backend_class lists an output in this session; (None, why not) otherwise."""
    reason = backend_class.requirement()
    if reason:
        return None, reason

    try:
        backend = backend_class()
        outputs = backend.outputs()
    except Exception as error:  # the tool, DBus or gi refused
        return None, str(error)

    if not outputs:
        return None, "no connected output"

    return backend, None


def survey():
    """(the first backend that works in the current session or None, [(backend name, why it does not
    work)] for the ones tried before it); each backend is probed once, since one may wait for its timeout."""
    reasons = []
    for backend_class in BACKENDS:
        backend, reason = probe(backend_class)
        if backend is not None:
            return backend, reasons

        reasons.append((backend_class.name, reason))

    return None, reasons


def detect():
    """The first backend that works in the current session, or None."""
    return survey()[0]


def command_line_connector():
    """Output of the virtual monitor's EDID at the current boot, or None."""
    try:
        command_line = KERNEL_COMMAND_LINE.read_text()
    except OSError:
        return None

    values = re.findall(r"\bdrm\.edid_firmware=(\S+)", command_line)
    if not values:
        return None

    return edid_output(values[-1])


def edid_output(value):
    """Output of our entry in a drm.edid_firmware value, whose OUTPUT:FILE entries are joined by
    commas: the kernel keeps the last value, and install-edid.sh keeps a user's own entries in it."""
    entries = (entry.rpartition(":") for entry in value.split(","))
    return next((output for output, _, file in entries if output and file in EDID_FILES), None)


def edid_matches(backend):
    """The outputs the backend lists that show the virtual monitor's EDID. The EDID may come through
    another tool, which also sees an output the backend leaves out (xrandr under kwin_x11, where
    KScreen drops an output that is off), so only listed ones count. An EDID that cannot be read
    (xrandr --verbose failing, Mutter's DBus not answering) gives none, which leaves the name
    matching."""
    try:
        found = backend.edid_connectors()
    except Exception:  # the tool, DBus or gi failed
        return []

    listed = backend.connectors()
    return [connector for connector in found if connector in listed]


def virtual_connectors(backend):
    """The outputs of the virtual monitor: the listed ones with its EDID, where the backend reads
    EDIDs; otherwise the one named as the kernel names the output of the EDID at this boot."""
    found = edid_matches(backend)
    if found:
        return found

    wanted = normalize(command_line_connector())
    return [connector for connector in backend.connectors() if normalize(connector) == wanted]


def pick_connector(backend):
    """The virtual monitor's output, if the backend sees it; otherwise the first connected one."""
    return next(iter(virtual_connectors(backend) + backend.connectors()), None)
