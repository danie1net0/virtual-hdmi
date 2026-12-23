"""
Remembered resolution: applies a mode and saves the choice, with an autostart entry that reapplies
it at login. GNOME is no exception: a mode it keeps by itself (monitors.xml) needs GNOME's own
confirmation, which goes back after 20 seconds when nobody is at the screen.

Each mode size also keeps its own desktop scale (settings.json), used every time
that size is applied. Without a saved scale, the size gets displays.auto_scale.

Every file is written whole or not at all (write_atomically), and settings.json changes under a lock
(settings_lock), so the window and the terminal saving at once lose nothing.
"""

import contextlib
import fcntl
import json
import os
import tempfile
from pathlib import Path

from virtual_monitor import displays, edid

LAUNCHER = Path(__file__).resolve().parent.parent / "virtual-monitor.py"
# The Desktop Entry spec, as install.sh escapes its launcher and autostart: inside the quotes of an
# Exec argument, ", `, $ and \ take a backslash; then every \ of the value is doubled (string
# escaping) and every % ("%%" is a literal %)
QUOTED_ARGUMENT_ESCAPES = str.maketrans({'"': '\\"', "`": "\\`", "$": "\\$", "\\": "\\\\"})
EXEC_VALUE_ESCAPES = str.maketrans({"\\": "\\\\", "%": "%%"})


def configuration_folder():
    configuration_home = os.environ.get("XDG_CONFIG_HOME")
    if configuration_home is None or not configuration_home.startswith("/"):
        return Path.home() / ".config"

    return Path(configuration_home)


def choice_file():
    return configuration_folder() / "virtual-monitor" / "mode.json"


def autostart_file():
    return configuration_folder() / "autostart" / "virtual-monitor-restore.desktop"


def settings_file():
    return configuration_folder() / "virtual-monitor" / "settings.json"


def write_atomically(path, text):
    """Writes text to path through a temporary file in its folder that then replaces it: a full disk or
    a crash leaves the old file whole, and a reader never sees half of one. The temporary file goes
    away when the write fails."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(descriptor, "w") as file:
            file.write(text)

        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise


@contextlib.contextmanager
def settings_lock():
    """Holds the lock on settings.json (settings.lock, next to it) until the block ends, so one save of
    a setting cannot drop what another one saves at the same time."""
    lock_path = settings_file().with_suffix(".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def exec_argument(value):
    """value as a quoted argument of a Desktop Entry Exec key."""
    quoted = '"' + value.translate(QUOTED_ARGUMENT_ESCAPES) + '"'
    return quoted.translate(EXEC_VALUE_ESCAPES)


def autostart_entry():
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Virtual monitor (restore resolution)\n"
        f"Exec=python3 {exec_argument(str(LAUNCHER))} --restore\n"
        "NoDisplay=true\n"
        "X-GNOME-Autostart-enabled=true\n"
    )


def save(connector, mode, virtual=False):
    """Remembers mode with its size and rate, and whether the rate is variable (VRR): KScreen numbers
    its modes again after a new EDID, and the id alone could name another resolution at the next
    restore. virtual says that connector is the virtual monitor's output, which another session may
    name otherwise."""
    saved = {
        "connector": connector,
        "mode": mode.id,
        "width": mode.width,
        "height": mode.height,
        "refresh": mode.refresh,
        "variable": mode.variable_rate,
        "virtual": virtual,
    }
    write_atomically(choice_file(), json.dumps(saved))
    write_atomically(autostart_file(), autostart_entry())


def remember_choice(backend, connector, mode):
    """Saves the choice of mode on connector, noting whether connector is the virtual monitor's output."""
    save(connector, mode, connector in displays.virtual_connectors(backend))


def load():
    """The remembered (connector, mode id, saved size, whether connector is the virtual monitor's
    output), or None if there is no valid choice. A choice saved by an older version is not the
    virtual monitor's."""
    with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
        saved = json.loads(choice_file().read_text())
        return saved["connector"], saved["mode"], saved_size(saved), saved.get("virtual") is True


def saved_size(saved):
    """The Mode.identity of a saved choice, (width, height, refresh, variable_rate); None in one saved by
    an older version, which has only the id. One saved before the VRR modes has a fixed rate."""
    if "width" not in saved:
        return None

    return saved["width"], saved["height"], saved["refresh"], saved.get("variable") is True


def size_key(width, height):
    return f"{width}x{height}"


def load_settings():
    """Saved settings of every mode size, {"2360x1640": {"scale": 1.25}}; {} if broken."""
    try:
        settings = json.loads(settings_file().read_text())
    except (OSError, ValueError):
        return {}

    if not isinstance(settings, dict):
        return {}

    return settings


def size_settings(width, height):
    """Saved settings of one mode size; {} when there are none."""
    settings = load_settings().get(size_key(width, height))
    if not isinstance(settings, dict):
        return {}

    return settings


def save_setting(width, height, name, value):
    """Saves a setting ("scale") of a mode size; None goes back to the default."""
    with settings_lock():
        update_setting(width, height, name, value)


def update_setting(width, height, name, value):
    """Reads settings.json, sets one setting of a mode size and writes it back; save_setting holds the lock."""
    settings = load_settings()
    key = size_key(width, height)
    entry = dict(size_settings(width, height))
    entry.pop(name, None)
    if value is not None:
        entry[name] = value

    settings[key] = entry
    if not entry:
        del settings[key]

    write_atomically(settings_file(), json.dumps(settings, indent=2, sort_keys=True))


def saved_number(value):
    """value, read from a JSON file, as a float; None when it is no number (true and false are not one)
    or a whole number too big for a float."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None

    with contextlib.suppress(OverflowError):
        return float(value)


def chosen_scale(settings):
    """The scale saved in the settings of a size; None (automatic) when none is saved or it is not a
    positive, finite number: a hand-edited settings.json may hold NaN, Infinity or 1e999, which
    json.loads reads, and which no desktop takes."""
    scale = saved_number(settings.get("scale"))
    if scale is None or not displays.valid_scale(scale):
        return None

    return scale


def saved_scale(settings, width, height):
    """The saved scale, or auto_scale when none is saved or it is not a positive number."""
    scale = chosen_scale(settings)
    if scale is None:
        return displays.auto_scale(width, height)

    return scale


def wanted_scale(mode):
    """The scale saved for the size of mode, or its auto_scale; the desktop may support only another one."""
    settings = size_settings(mode.width, mode.height)
    return saved_scale(settings, mode.width, mode.height)


def supported_choice(mode, scale):
    """The scale the desktop supports on mode closest to a chosen scale; None (automatic) stays None."""
    if scale is None:
        return None

    return mode.supported_scale(scale)


def change_for(connector, mode):
    """The ModeChange that applies mode with the scale saved for its size."""
    return displays.ModeChange(connector, mode.id, wanted_scale(mode))


def apply_mode(backend, connector, mode, remember):
    """Applies mode with the scale saved for its size and, with remember, saves the choice."""
    backend.apply(change_for(connector, mode))

    if remember:
        remember_choice(backend, connector, mode)


def apply_with_scale(backend, connector, mode, scale, remember):
    """Saves scale for the size of mode (None is the default), or the closest one the desktop supports
    on mode, which it would take instead, and applies mode with it. When the display refuses it, the
    size gets its old scale back: kept, it would make every later switch to that size fail the same
    way, --restore at login included."""
    old_scale = size_settings(mode.width, mode.height).get("scale")
    save_setting(mode.width, mode.height, "scale", supported_choice(mode, scale))
    try:
        backend.apply(change_for(connector, mode))
    except Exception:
        save_setting(mode.width, mode.height, "scale", old_scale)
        raise

    if remember:
        remember_choice(backend, connector, mode)


def virtual_outputs(backend, virtual):
    """The virtual monitor's outputs in this session, for a choice made on it; [] for another one."""
    if not virtual:
        return []

    return displays.virtual_connectors(backend)


def remembered_connector(backend, connector, virtual):
    """The listed output of the remembered connector. For the virtual monitor's, its output in this
    session: a session of another type may name it otherwise (HDMI-A-0 in X11 with amdgpu for the
    HDMI-A-1 of Wayland). Otherwise the output of the same name, HDMI-A-1 also matching HDMI-1; the
    connector itself when no output matches."""
    wanted = displays.normalize(connector)
    named = [name for name in backend.connectors() if displays.normalize(name) == wanted]
    return next(iter(virtual_outputs(backend, virtual) + named), connector)


def remembered_mode(backend, connector, mode_id, size):
    """The listed mode of the remembered choice, found by its size and the closest rate of the same kind
    (fixed or variable) when they were saved (another backend or a new EDID may give the mode another
    rate), by its id otherwise."""
    if size is None:
        return backend.find_mode(connector, mode_id)

    return displays.nearest_rate(backend.modes(connector), size)


def added_mode(backend, connector, size):
    """The remembered size (a Mode.identity) given back to connector by a display tool that adds modes:
    xrandr forgets a mode it added when the X server ends. None when the tool adds none, or the choice has
    no size or one beyond the modes an EDID takes."""
    if size is None or not backend.adds_modes:
        return None

    width, height, refresh, _variable_rate = size
    try:
        timing = edid.best_safe_timing(width, height, refresh)
    except edid.EdidError:
        return None

    backend.add_mode(connector, timing)
    return displays.nearest_rate(backend.modes(connector), size)


def restore(backend):
    """Reapplies the remembered choice, if there is one."""
    remembered = load()
    if remembered is None:
        return

    # A new EDID may no longer have it, and kscreen-doctor ends with status 0 on a mode it does not know
    saved_connector, mode_id, size, virtual = remembered
    connector = remembered_connector(backend, saved_connector, virtual)
    mode = remembered_mode(backend, connector, mode_id, size) or added_mode(backend, connector, size)
    if mode is None:
        raise displays.DisplayError(f"{saved_connector} no longer lists the remembered mode {mode_id}")

    backend.apply(change_for(connector, mode))
