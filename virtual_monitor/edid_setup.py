"""
Sets up the virtual monitor on any machine: picks the video output that gets the EDID, generates
the EDID of the modes (edid.py) and builds the scripts/install-edid.sh command that cli.py and
window.py run.

Any other size, such as the screen of the computer that connects, comes without a reboot: the
scripts/set-edid.sh command gives the virtual monitor an EDID with that size and the modes it has
now, so a size asked for before stays and needs no password again, and the desktop lists the size
once the output comes back.

The output is the one the current boot already uses for the EDID, or else a free external output
(nothing plugged in), HDMI first, then DisplayPort and DVI, or else a virtual machine's (the
Virtual kind: virtio-gpu, QXL, Bochs). Built-in panels (eDP, LVDS, DSI) never get it. Outputs come
from /sys/class/drm, as cardN-NAME folders. A virtual machine's driver reads an EDID only at boot,
and none at all when the hypervisor passes it none, so a Virtual output also gets its first size
through the kernel's video= parameter, and a new size there comes at the next boot.
"""

import atexit
import contextlib
import re
import shutil
import tempfile
import time
from pathlib import Path

from virtual_monitor import displays, edid

DRM = Path("/sys/class/drm")
INSTALL_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "install-edid.sh"
SET_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "set-edid.sh"
NOT_INSTALLED = (
    "The virtual monitor is not installed at this boot, so no output takes a new EDID. Install it "
    "first and reboot: virtual-monitor --install-edid"
)
# When the output switched is not the virtual monitor's, which takes the new EDID
NOT_VIRTUAL_OUTPUT = (
    "{connector} does not list {size}, and a new size goes only to the virtual monitor's output, which "
    "the desktop does not list now, as when it is off: turn it on in the display settings first"
)
# The desktop lists the new size a moment after the output comes back
WAIT_ATTEMPTS = 20
WAIT_MILLISECONDS = 500
# A listed rate this close to the rate of the EDID's timing is that timing: the display tools round it
# (xrandr to 0.01 Hz, KScreen and wlr-randr to 0.001 Hz), while the rates of the other modes of a size
# are whole hertz away
RATE_TOLERANCE_HZ = 0.25
BUILT_IN = ("eDP", "LVDS", "DSI", "DPI", "Virtual", "Writeback")
PREFERRED_KINDS = ("HDMI", "DP", "DVI")
# When save_edid cannot write the EDID file: TMPDIR full, read-only or gone
WRITE_FAILED = "Cannot write the EDID file, so nothing changed: {error}"
# The folders of the EDID files save_edid wrote, until remove_edids removes them
EDID_FOLDERS = []


def connector_name(folder):
    """HDMI-A-1 for the folder card1-HDMI-A-1; None for a folder that is not an output (card1, version)."""
    found = re.fullmatch(r"card\d+-(.+)", folder.name)
    if not found:
        return None

    return found.group(1)


def kind(connector):
    return connector.split("-")[0]


def read_status(folder):
    """Connection status of the output in folder, or None when it has none."""
    with contextlib.suppress(OSError):
        return (folder / "status").read_text().strip()


def output_folders(drm=DRM):
    """(name, folder) of every output, by folder name."""
    try:
        folders = sorted(drm.iterdir())
    except OSError:
        return []

    named = [(connector_name(folder), folder) for folder in folders]
    return [(name, folder) for name, folder in named if name]


def outputs(drm=DRM):
    """(name, status) of every output."""
    statuses = [(name, read_status(folder)) for name, folder in output_folders(drm)]
    return [(name, status) for name, status in statuses if status]


def external_outputs(drm=DRM):
    """(name, status) of every output that is not a built-in panel."""
    return [(name, status) for name, status in outputs(drm) if kind(name) not in BUILT_IN]


def virtual_output(drm=DRM):
    """The video output of a virtual machine, which virtio-gpu, QXL, Bochs and VMware name Virtual-N
    (the first one by name when it has several); None on other machines."""
    names = [name for name, _status in outputs(drm) if kind(name) == "Virtual"]
    return min(names, default=None)


def read_edid(folder):
    """The EDID the output in folder has now; empty when it has none or it cannot be read."""
    with contextlib.suppress(OSError):
        return (folder / "edid").read_bytes()

    return b""


def current_timings(connector, drm=DRM):
    """The modes of the EDID made here that connector has now, as the kernel read it (edid.read_timings);
    none when it has another EDID or none."""
    edids = [read_edid(folder) for name, folder in output_folders(drm) if name == connector]
    ours = [data for data in edids if len(data) == 2 * edid.BLOCK_BYTES and edid.is_virtual_monitor(data)]
    if not ours:
        return []

    return edid.read_timings(ours[0])


def preference(connector):
    """Sort key: HDMI, then DP, then DVI, then the rest; by name within a kind."""
    position = len(PREFERRED_KINDS)
    if kind(connector) in PREFERRED_KINDS:
        position = PREFERRED_KINDS.index(kind(connector))

    return position, connector


def free_output(drm=DRM):
    """The preferred external output with nothing plugged in, or None."""
    free = [name for name, status in external_outputs(drm) if status == "disconnected"]
    if not free:
        return None

    return min(free, key=preference)


def target_output(drm=DRM):
    """The output that gets the virtual monitor: the one this boot already uses, else a free one, else
    a virtual machine's."""
    return displays.command_line_connector() or free_output(drm) or virtual_output(drm)


def write_edid(modes):
    """Generates the EDID of the modes into a temporary file (save_edid) and returns its path; raises
    EdidError for modes it cannot hold, and OSError as save_edid does."""
    _timings, data = edid.generate(modes)
    return save_edid(data)


def save_edid(data):
    """Writes the EDID data into a temporary file and returns its path; raises OSError when the
    temporary folder is full or cannot be written (WRITE_FAILED says it). remove_edids removes it."""
    folder = Path(tempfile.mkdtemp(prefix="edid-"))
    EDID_FOLDERS.append(folder)
    path = folder / "virtual-monitor.bin"
    path.write_bytes(data)
    return path


def remove_edids():
    """Removes the EDID files of save_edid and their folders: install-edid.sh and set-edid.sh copy
    the file, which is of no use once the command that took it has ended. The window removes them
    when its command ends; the terminal, whose process ends right after the command, at exit. A
    folder already gone (a cleaner of /tmp) is no error."""
    folders = list(EDID_FOLDERS)
    EDID_FOLDERS.clear()
    for folder in folders:
        shutil.rmtree(folder, ignore_errors=True)


atexit.register(remove_edids)


def boot_mode(timing):
    """The MODE of install-edid.sh for timing (an edid.Timing): the video= parameter takes whole hertz."""
    return f"{timing.width}x{timing.height}@{round(timing.refresh)}"


def install_command(edid_path, connector, elevate):
    """The command that installs edid_path on connector, run through elevate (sudo, pkexec or nothing).
    A Virtual output also gets the first mode of the EDID as the MODE of install-edid.sh: its driver
    reads no EDID when the hypervisor passes it none."""
    command = [*elevate, "bash", str(INSTALL_SCRIPT), str(edid_path), connector]
    if kind(connector) != "Virtual":
        return command

    first = edid.read_timings(Path(edid_path).read_bytes())[0]
    return [*command, boot_mode(first)]


def same_size(first, second):
    return (first.width, first.height) == (second.width, second.height)


def custom_timings(timing, current):
    """The modes of an EDID with the size of timing first, so the desktop prefers it, then the modes
    of current (the ones the virtual monitor has now, or the default modes when it has none made
    here), so a size asked for before needs no new EDID again. The mode of current of the same size
    leaves, so the size keeps the clock or rate asked for, and so do the last ones beyond the
    MAXIMUM_MODES an EDID holds: the default modes first, then the sizes asked for longest ago."""
    kept = current or [edid.parse_mode(mode) for mode in edid.DEFAULT_MODES]
    others = [mode for mode in kept if not same_size(mode, timing)]
    return [timing, *others][: edid.MAXIMUM_MODES]


def size_mode(modes, timing):
    """The listed mode with the size of timing and the rate closest to it, or None."""
    sized = [mode for mode in modes if same_size(mode, timing)]
    if not sized:
        return None

    return min(sized, key=lambda mode: abs(mode.refresh - timing.refresh))


def listed_mode(modes, text, timing):
    """The listed mode that gives the size in text (whose timing is timing), or None when the EDID has
    to change: no mode has that size, or the text asks for a clock or a rate (@, :)."""
    if "@" in text or ":" in text:
        return None

    return size_mode(modes, timing)


def listed_modes(backend, connector):
    """The modes of the output; none while the output is away, between going off and coming back."""
    try:
        return backend.modes(connector)
    except displays.DisplayError:
        return []


def listing(modes):
    """What tells the modes an output lists apart: the id, size and rate of each one, in order (KScreen
    numbers its modes by position), without which one is current."""
    return [(mode.id, *mode.size_and_rate) for mode in modes]


def same_rate(mode, timing):
    return abs(mode.refresh - timing.refresh) <= RATE_TOLERANCE_HZ


def new_size_mode(modes, timing, before, last):
    """The mode of the size and rate of timing in modes, which the output lists now, once the listing
    differs from before (listing() of the modes listed before the new EDID). Until the desktop reads
    the new EDID it may still list the old modes, whose mode of that size may have another rate or, in
    KScreen, an id that the new listing gives another mode. A new EDID with the same modes leaves the
    listing as it was: the last check (last) takes the mode without a change. None when there is no
    such mode yet."""
    if listing(modes) == before and not last:
        return None

    mode = size_mode(modes, timing)
    if mode is None or not same_rate(mode, timing):
        return None

    return mode


def wait_for_size(backend, connector, timing, before):
    """The mode the new EDID gives the size of timing (new_size_mode, before being the listing of the
    output before the EDID changed) once the desktop lists it, checked every WAIT_MILLISECONDS; None
    after WAIT_ATTEMPTS checks."""
    for _attempt in range(WAIT_ATTEMPTS - 1):
        mode = new_size_mode(listed_modes(backend, connector), timing, before, False)
        if mode is not None:
            return mode

        time.sleep(WAIT_MILLISECONDS / 1000)

    return new_size_mode(listed_modes(backend, connector), timing, before, True)


def add_size(backend, connector, timing):
    """Gives connector, which does not list the size of timing, a mode of it through the display tool
    (Backend.add_mode, with no EDID) and returns that mode; None when the output still does not list it."""
    backend.add_mode(connector, timing)
    return size_mode(backend.modes(connector), timing)


def set_command(edid_path, connector, elevate):
    """The command that gives connector the EDID in edid_path right away, through elevate."""
    return [*elevate, "bash", str(SET_SCRIPT), str(edid_path), connector]


def size_refusal(backend, connector, size):
    """Why a new EDID cannot give connector, which does not list size, that size: NOT_INSTALLED when
    the virtual monitor is not installed at this boot, NOT_VIRTUAL_OUTPUT when connector is not its
    output; "" when it can. The EDID goes to the virtual monitor's output, and pick_connector takes
    another one when the desktop does not list it: wlr-randr, KScreen and cosmic-randr leave out an
    output that is off, and waiting on another would end with no new mode."""
    if displays.command_line_connector() is None:
        return NOT_INSTALLED

    if connector in displays.virtual_connectors(backend):
        return ""

    return NOT_VIRTUAL_OUTPUT.format(connector=connector, size=size)


def size_command(timing, elevate):
    """The command that gives the virtual monitor, installed at this boot (size_refusal), an EDID with
    the size of timing and the modes it has now (custom_timings), through elevate."""
    connector = displays.command_line_connector()
    timings = custom_timings(timing, current_timings(connector))
    return set_command(save_edid(edid.build_edid(timings, edid.DEFAULT_VICS)), connector, elevate)


def at_boot(backend):
    """Whether a new size comes only at the next boot: in a virtual machine, whose driver does not read
    a new EDID while it runs, unless the display tool adds modes (Backend.adds_modes)."""
    return not backend.adds_modes and virtual_output() is not None


def boot_size_command(timing, elevate):
    """The command that installs, through elevate, the virtual monitor on the virtual machine's output
    with the size of timing first, which video= also gives it, and the modes its EDID has now
    (custom_timings): the desktop lists the size after the next boot."""
    connector = virtual_output()
    timings = custom_timings(timing, current_timings(connector))
    return install_command(save_edid(edid.build_edid(timings, edid.DEFAULT_VICS)), connector, elevate)
