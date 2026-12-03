"""
Finds the graphical session of the current user when the environment does not point to it, as in a
shell opened over SSH or on a text console. Only fills what is missing, never changes what is set:

  XDG_RUNTIME_DIR           /run/user/<uid>
  DBUS_SESSION_BUS_ADDRESS  the session bus in it (GNOME is reached through DBus)
  WAYLAND_DISPLAY           the first wayland-N socket in it (KDE, wlroots compositors), unless
                            XDG_SESSION_TYPE says x11: there a socket is a nested compositor's
  DISPLAY                   the X server socket in /tmp/.X11-unix (X11, or XWayland): the lowest one the
                            user owns, else the lowest one (the login screen may hold :0)
  XAUTHORITY                for a local display (:N, set or found), the X cookie that the display
                            manager or the compositor wrote, else ~/.Xauthority

A wayland-N socket counts only when it accepts a connection: a compositor that crashed leaves its
socket behind, which would hide a live one with a higher number, and with it the Wayland tools
would fail to connect instead of saying the session is not Wayland. A shell that has no session
type of x11 (over SSH, even with DISPLAY=:0 exported, or in a desktop started with startx) cannot
tell an X11 desktop that runs a nested compositor from a Wayland desktop, so it takes the socket
for the session's. The other sockets are only looked at, never connected to: systemd starts the service behind a socket
it holds (and GNOME starts XWayland) on the first connection. It only finds sessions of the same
user: the sockets of other users are not readable anyway.
"""

import contextlib
import os
import re
import socket
import stat
from pathlib import Path

RUNTIME_ROOT = Path("/run/user")
X11_SOCKETS = Path("/tmp/.X11-unix")
# Where GDM, GNOME's XWayland, SDDM and startx-style logins leave the X cookie
XAUTHORITY_PATTERNS = ("gdm/Xauthority", ".mutter-Xwaylandauth.*", "xauth_*")


def is_socket(path):
    try:
        return stat.S_ISSOCK(path.stat().st_mode)
    except OSError:
        return False


def accepts_connection(path):
    """True when path is a Unix socket that something listens on; a file or a stale socket refuses."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        try:
            client.connect(str(path))
        except OSError:
            return False

    return True


def runtime_folder(environment, uid, root=RUNTIME_ROOT):
    """XDG_RUNTIME_DIR, or /run/user/<uid> when it exists; None without either."""
    if environment.get("XDG_RUNTIME_DIR"):
        return Path(environment["XDG_RUNTIME_DIR"])

    folder = root / str(uid)
    if not folder.is_dir():
        return None

    return folder


def socket_number(path, prefix):
    """N of a socket named prefix + N, or None for another name (wayland-0.lock, X0-lock)."""
    found = re.fullmatch(re.escape(prefix) + r"(\d+)", path.name)
    if not found:
        return None

    return int(found.group(1))


def owner(path):
    """User id that owns path, or None when it cannot be read."""
    with contextlib.suppress(OSError):
        return path.stat().st_uid


def lowest_socket(folder, prefix, uid=None, usable=is_socket):
    """Name of the prefix + N socket in folder with the lowest N, those owned by uid first; or None.
    usable(path) says whether a socket of that name counts; no other entry is tried."""
    try:
        entries = list(folder.iterdir())
    except OSError:
        return None

    numbered = [(socket_number(entry, prefix), entry) for entry in entries]
    ranked = [(owner(entry) != uid, number, entry.name) for number, entry in numbered if number is not None and usable(entry)]
    if not ranked:
        return None

    return min(ranked)[2]


def runtime_cookies(runtime):
    """The X cookie files the display manager or the compositor left in the runtime folder."""
    candidates = []
    if runtime is None:
        return candidates

    for pattern in XAUTHORITY_PATTERNS:
        candidates.extend(sorted(runtime.glob(pattern)))

    return candidates


def xauthority(runtime, home):
    """The first X cookie file found, or None. ~/.Xauthority comes last: sshd writes it at every
    ssh -X login, and then it may hold only the forwarded displays."""
    candidates = runtime_cookies(runtime)
    candidates.append(home / ".Xauthority")
    return next((str(candidate) for candidate in candidates if candidate.is_file()), None)


def add_bus_variable(found, environment, runtime):
    if not environment.get("DBUS_SESSION_BUS_ADDRESS") and is_socket(runtime / "bus"):
        found["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={runtime / 'bus'}"


def add_wayland_variable(found, environment, runtime):
    """An X11 desktop may run a Wayland compositor in a window (weston for Waydroid, cage), whose
    socket is not the session's. DISPLAY does not tell: over SSH it is often exported as :0 on a
    Wayland desktop, where :0 is XWayland."""
    if environment.get("WAYLAND_DISPLAY") or environment.get("XDG_SESSION_TYPE") == "x11":
        return

    wayland = lowest_socket(runtime, "wayland-", usable=accepts_connection)
    if wayland is None:
        return

    found["WAYLAND_DISPLAY"] = wayland


def add_display_variable(found, environment, x11_sockets, uid):
    if environment.get("DISPLAY"):
        return

    x11_socket = lowest_socket(x11_sockets, "X", uid)
    if x11_socket is None:
        return

    found["DISPLAY"] = f":{x11_socket[1:]}"


def add_xauthority_variable(found, environment, runtime, home):
    """Also when DISPLAY=:0 comes exported over SSH. A forwarded display (localhost:10.0) keeps the
    cookie that ssh -X wrote, which X finds by itself."""
    display = found.get("DISPLAY") or environment.get("DISPLAY")
    if environment.get("XAUTHORITY") or not str(display).startswith(":"):
        return

    cookie = xauthority(runtime, home)
    if cookie is None:
        return

    found["XAUTHORITY"] = cookie


def missing_variables(environment, uid, home, runtime_root=RUNTIME_ROOT, x11_sockets=X11_SOCKETS):
    """The session variables the environment lacks and this user's session provides."""
    found = {}
    runtime = runtime_folder(environment, uid, runtime_root)
    add_runtime_variables(found, environment, runtime)
    add_display_variable(found, environment, x11_sockets, uid)
    add_xauthority_variable(found, environment, runtime, home)
    return found


def add_runtime_variables(found, environment, runtime):
    """XDG_RUNTIME_DIR and the sockets in it. A system without logind (Void, Alpine, Devuan) may have
    no runtime folder, and an X11 session is still found through /tmp/.X11-unix."""
    if runtime is None:
        return

    if not environment.get("XDG_RUNTIME_DIR"):
        found["XDG_RUNTIME_DIR"] = str(runtime)

    add_bus_variable(found, environment, runtime)
    add_wayland_variable(found, environment, runtime)


def attach():
    """Completes os.environ with the user's graphical session."""
    os.environ.update(missing_variables(os.environ, os.getuid(), Path.home()))
