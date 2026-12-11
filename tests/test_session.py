import os
import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from virtual_monitor import session


def cookie_entry(number, address=b"tjpr"):
    """One entry of an X cookie file, as xauth writes it: family 256 (local), then each field after
    its two-byte length."""
    fields = (address, number, b"MIT-MAGIC-COOKIE-1", bytes(range(16)))
    return (256).to_bytes(2, "big") + b"".join(len(field).to_bytes(2, "big") + field for field in fields)


class SessionTestCase(unittest.TestCase):
    """A fake /run/user/1000, /tmp/.X11-unix, /proc and home, with real Unix sockets (under /tmp: short
    paths). The processes in the fake /proc are the test user's: tests that need uid 1000 patch owner."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.runtime_root = self.base / "run"
        self.runtime = self.runtime_root / "1000"
        self.x11 = self.base / "x11"
        self.home = self.base / "home"
        self.processes = self.base / "proc"
        for path in (self.runtime, self.x11, self.home, self.processes):
            path.mkdir(parents=True)

    def make_socket(self, path):
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(server.close)
        server.bind(str(path))
        server.listen()
        return path

    def make_stale_socket(self, path):
        """The socket file a process that crashed leaves behind: nothing listens on it."""
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(str(path))
        server.close()
        return path

    def make_process(self, pid, **environment):
        """A process in the fake /proc, started with environment."""
        folder = self.processes / str(pid)
        folder.mkdir()
        (folder / "environ").write_bytes(b"".join(f"{name}={value}".encode() + b"\0" for name, value in environment.items()))
        return folder

    def missing(self, environment=None):
        return session.missing_variables(environment or {}, 1000, self.home, self.runtime_root, self.x11, self.processes)


class MissingVariablesTest(SessionTestCase):
    def test_finds_a_full_wayland_session(self):
        self.make_socket(self.runtime / "bus")
        self.make_socket(self.runtime / "wayland-1")
        self.make_socket(self.runtime / "wayland-0")
        (self.runtime / "wayland-0.lock").write_text("")
        self.make_socket(self.x11 / "X1")
        self.make_socket(self.x11 / "X0")
        (self.runtime / ".mutter-Xwaylandauth.ABC123").write_text("cookie")

        self.assertEqual(
            self.missing(),
            {
                "XDG_RUNTIME_DIR": str(self.runtime),
                "DBUS_SESSION_BUS_ADDRESS": f"unix:path={self.runtime / 'bus'}",
                "WAYLAND_DISPLAY": "wayland-0",
                "DISPLAY": ":0",
                "XAUTHORITY": str(self.runtime / ".mutter-Xwaylandauth.ABC123"),
            },
        )

    def test_keeps_what_is_already_set(self):
        self.make_socket(self.runtime / "bus")
        self.make_socket(self.runtime / "wayland-0")
        self.make_socket(self.x11 / "X0")
        (self.home / ".Xauthority").write_text("cookie")
        environment = {
            "XDG_RUNTIME_DIR": str(self.runtime),
            "DBUS_SESSION_BUS_ADDRESS": "unix:path=/elsewhere",
            "WAYLAND_DISPLAY": "wayland-9",
            "DISPLAY": ":5",
            "XAUTHORITY": "/mine",
        }

        self.assertEqual(self.missing(environment), {})

    def test_keeps_a_set_xauthority(self):
        self.make_socket(self.x11 / "X0")
        (self.home / ".Xauthority").write_text("cookie")

        self.assertEqual(self.missing({"XAUTHORITY": "/mine"}), {"XDG_RUNTIME_DIR": str(self.runtime), "DISPLAY": ":0"})

    def test_x11_session_prefers_the_display_manager_cookie_to_the_home_one(self):
        """sshd writes ~/.Xauthority at every ssh -X login, maybe with only the forwarded displays."""
        self.make_socket(self.x11 / "X0")
        (self.home / ".Xauthority").write_text("cookie")
        (self.runtime / "gdm").mkdir()
        (self.runtime / "gdm/Xauthority").write_text("cookie")

        self.assertEqual(self.missing()["XAUTHORITY"], str(self.runtime / "gdm/Xauthority"))

    def test_x11_session_falls_back_to_the_home_cookie(self):
        self.make_socket(self.x11 / "X0")
        (self.home / ".Xauthority").write_text("cookie")

        self.assertEqual(self.missing()["XAUTHORITY"], str(self.home / ".Xauthority"))

    def test_an_exported_local_display_gets_the_cookie(self):
        (self.runtime / "xauth_KdRtZp").write_text("cookie")
        self.assertEqual(self.missing({"DISPLAY": ":0"}), {"XDG_RUNTIME_DIR": str(self.runtime), "XAUTHORITY": str(self.runtime / "xauth_KdRtZp")})

    def test_a_forwarded_display_keeps_its_own_cookie(self):
        (self.runtime / "xauth_KdRtZp").write_text("cookie")
        self.assertEqual(self.missing({"DISPLAY": "localhost:10.0"}), {"XDG_RUNTIME_DIR": str(self.runtime)})

    def test_display_manager_cookies(self):
        for name in ("gdm/Xauthority", "xauth_KdRtZp"):
            with self.subTest(name=name):
                self.setUp()
                self.make_socket(self.x11 / "X0")
                cookie = self.runtime / name
                cookie.parent.mkdir(exist_ok=True)
                cookie.write_text("cookie")
                self.assertEqual(self.missing()["XAUTHORITY"], str(cookie))

    def test_display_prefers_the_socket_the_user_owns(self):
        self.make_socket(self.x11 / "X0")
        self.make_socket(self.x11 / "X1")
        self.make_socket(self.x11 / "X2")
        owners = {"X0": 120, "X1": 1000, "X2": 1000}
        with mock.patch.object(session, "owner", side_effect=lambda path: owners[path.name]):
            self.assertEqual(self.missing()["DISPLAY"], ":1")

    def test_display_with_a_cookie_comes_before_one_the_user_owns(self):
        """LightDM runs the desktop's server as root; an Xvfb the user started keeps its cookie elsewhere."""
        self.make_socket(self.x11 / "X0")
        self.make_socket(self.x11 / "X98")
        (self.home / ".Xauthority").write_bytes(cookie_entry(b"0"))
        owners = {"X0": 0, "X98": 1000}
        with mock.patch.object(session, "owner", side_effect=lambda path: owners[path.name]):
            missing = self.missing()

        self.assertEqual((missing["DISPLAY"], missing["XAUTHORITY"]), (":0", str(self.home / ".Xauthority")))

    def test_among_displays_with_a_cookie_the_user_owned_one_comes_first(self):
        self.make_socket(self.x11 / "X1")
        self.make_socket(self.x11 / "X2")
        self.make_socket(self.x11 / "X3")
        (self.home / ".Xauthority").write_bytes(cookie_entry(b"1") + cookie_entry(b"2"))
        owners = {"X1": 0, "X2": 1000, "X3": 1000}
        with mock.patch.object(session, "owner", side_effect=lambda path: owners[path.name]):
            self.assertEqual(self.missing()["DISPLAY"], ":2")

    def test_a_cookie_without_display_number_is_for_every_display(self):
        """As GNOME's XWayland writes it."""
        (self.runtime / "gdm").mkdir()
        (self.runtime / "gdm/Xauthority").write_bytes(cookie_entry(b"1"))
        xwayland = self.runtime / ".mutter-Xwaylandauth.ABC123"
        xwayland.write_bytes(cookie_entry(b""))

        self.assertEqual(self.missing({"DISPLAY": ":0"})["XAUTHORITY"], str(xwayland))

    def test_xauthority_is_the_file_with_the_cookie_of_the_display(self):
        (self.runtime / "gdm").mkdir()
        (self.runtime / "gdm/Xauthority").write_bytes(cookie_entry(b"1"))
        (self.home / ".Xauthority").write_bytes(cookie_entry(b"10") + cookie_entry(b"0"))
        home, display_manager = self.home / ".Xauthority", self.runtime / "gdm/Xauthority"
        expected = {":0": home, ":0.0": home, ":1.0": display_manager, ":5": display_manager}
        for display, cookie in expected.items():
            with self.subTest(display=display):
                self.assertEqual(self.missing({"DISPLAY": display})["XAUTHORITY"], str(cookie))

    def test_the_display_the_user_processes_use_comes_before_a_stale_cookie(self):
        """A VDI desktop: its server runs as the user on :99 with the cookie in a file of its own, while
        ~/.Xauthority keeps a cookie of a session that ended on :0, now the login screen's."""
        self.make_socket(self.x11 / "X0")
        self.make_socket(self.x11 / "X99")
        (self.home / ".Xauthority").write_bytes(cookie_entry(b"0"))
        vdi_cookie = self.base / "xorg.auth"
        vdi_cookie.write_bytes(cookie_entry(b"99"))
        self.make_process(2734283, DISPLAY=":99", XAUTHORITY=str(vdi_cookie), XDG_SESSION_TYPE="x11")
        self.make_process(2734743, DISPLAY=":99.0", XAUTHORITY=str(vdi_cookie))
        owners = {"X0": 0, "X99": 1000}
        with mock.patch.object(session, "owner", side_effect=lambda path: owners.get(path.name, 1000)):
            missing = self.missing()

        self.assertEqual((missing["DISPLAY"], missing["XAUTHORITY"]), (":99", str(vdi_cookie)))

    def test_among_displays_the_user_processes_use_the_one_with_a_cookie_comes_first(self):
        """LightDM's desktop on :0 and an Xvfb the user started on :98, with its cookie elsewhere."""
        self.make_socket(self.x11 / "X0")
        self.make_socket(self.x11 / "X98")
        (self.home / ".Xauthority").write_bytes(cookie_entry(b"0"))
        self.make_process(10, DISPLAY=":98")
        self.make_process(20, DISPLAY=":0", XAUTHORITY=str(self.home / ".Xauthority"))
        owners = {"X0": 0, "X98": 1000}
        with mock.patch.object(session, "owner", side_effect=lambda path: owners.get(path.name, 1000)):
            self.assertEqual(self.missing()["DISPLAY"], ":0")

    def test_processes_of_other_users_do_not_count(self):
        self.make_socket(self.x11 / "X0")
        self.make_socket(self.x11 / "X5")
        self.make_process(10, DISPLAY=":5")
        owners = {"X0": 1000, "X5": 1000, "10": 120}
        with mock.patch.object(session, "owner", side_effect=lambda path: owners[path.name]):
            self.assertEqual(self.missing()["DISPLAY"], ":0")

    def test_xauthority_is_the_one_most_processes_on_the_display_use(self):
        self.make_socket(self.x11 / "X0")
        common, rare = self.base / "common", self.base / "rare"
        common.write_text("cookie")
        rare.write_text("cookie")
        self.make_process(1, DISPLAY=":0", XAUTHORITY=str(rare))
        self.make_process(2, DISPLAY=":0", XAUTHORITY=str(common))
        self.make_process(3, DISPLAY=":0.0", XAUTHORITY=str(common))
        self.make_process(4, DISPLAY=":1", XAUTHORITY=str(rare))
        self.make_process(5, DISPLAY=":1", XAUTHORITY=str(rare))
        with mock.patch.object(session, "owner", return_value=1000):
            self.assertEqual(self.missing({"DISPLAY": ":0"})["XAUTHORITY"], str(common))

    def test_a_process_cookie_that_is_gone_falls_back_to_the_cookie_files(self):
        (self.home / ".Xauthority").write_bytes(cookie_entry(b"0"))
        self.make_process(1, DISPLAY=":0", XAUTHORITY=str(self.base / "gone"))
        self.make_process(2, DISPLAY=":0", XAUTHORITY=str(self.base / "gone"))
        self.make_process(3, DISPLAY=":0")
        with mock.patch.object(session, "owner", return_value=1000):
            self.assertEqual(self.missing({"DISPLAY": ":0"})["XAUTHORITY"], str(self.home / ".Xauthority"))

    def test_owner_of_a_missing_path(self):
        self.assertIsNone(session.owner(self.base / "gone"))
        self.assertEqual(session.owner(self.base), os.getuid())

    def test_display_without_cookie(self):
        self.make_socket(self.x11 / "X2")
        self.assertEqual(self.missing(), {"XDG_RUNTIME_DIR": str(self.runtime), "DISPLAY": ":2"})

    def test_ignores_files_and_names_that_are_not_sockets(self):
        (self.runtime / "bus").write_text("not a socket")
        (self.runtime / "wayland-0").write_text("not a socket")
        self.make_socket(self.runtime / "wayland-x")
        self.make_socket(self.x11 / "X0-lock")
        (self.x11 / "X1").write_text("not a socket")

        self.assertEqual(self.missing(), {"XDG_RUNTIME_DIR": str(self.runtime)})

    def test_skips_a_wayland_socket_nothing_listens_on(self):
        self.make_stale_socket(self.runtime / "wayland-0")
        self.make_socket(self.runtime / "wayland-1")

        self.assertEqual(self.missing(), {"XDG_RUNTIME_DIR": str(self.runtime), "WAYLAND_DISPLAY": "wayland-1"})

    def test_connects_only_to_wayland_sockets(self):
        """systemd starts the service behind a socket it holds, and GNOME XWayland, on a connection."""
        self.make_stale_socket(self.runtime / "bus")
        self.make_socket(self.runtime / "pipewire-0")
        self.make_socket(self.runtime / "wayland-0")
        self.make_stale_socket(self.x11 / "X0")
        with mock.patch.object(session, "accepts_connection", wraps=session.accepts_connection) as accepts_connection:
            missing = self.missing()

        self.assertEqual(
            missing,
            {
                "XDG_RUNTIME_DIR": str(self.runtime),
                "DBUS_SESSION_BUS_ADDRESS": f"unix:path={self.runtime / 'bus'}",
                "WAYLAND_DISPLAY": "wayland-0",
                "DISPLAY": ":0",
            },
        )
        self.assertEqual([call.args[0].name for call in accepts_connection.call_args_list], ["wayland-0"])

    def test_an_x11_desktop_does_not_take_a_nested_compositor_for_its_own(self):
        self.make_socket(self.runtime / "wayland-0")
        with mock.patch.object(session, "accepts_connection") as accepts_connection:
            missing = self.missing({"DISPLAY": ":0", "XDG_SESSION_TYPE": "x11"})

        self.assertEqual(missing, {"XDG_RUNTIME_DIR": str(self.runtime)})
        accepts_connection.assert_not_called()

    def test_an_ssh_shell_finds_the_wayland_session(self):
        self.make_socket(self.runtime / "wayland-0")
        for environment in (
            {"XDG_SESSION_TYPE": "tty"},
            {"DISPLAY": "localhost:10.0"},
            {"DISPLAY": ":0", "XDG_SESSION_TYPE": "tty"},
        ):
            with self.subTest(environment=environment):
                self.assertEqual(self.missing(environment)["WAYLAND_DISPLAY"], "wayland-0")

    def test_a_set_wayland_display_connects_to_nothing(self):
        self.make_socket(self.runtime / "wayland-0")
        with mock.patch.object(session, "accepts_connection") as accepts_connection:
            missing = self.missing({"WAYLAND_DISPLAY": "wayland-5"})

        self.assertNotIn("WAYLAND_DISPLAY", missing)
        accepts_connection.assert_not_called()

    def test_without_runtime_folder_still_finds_the_x11_session(self):
        """Without logind (Void, Alpine, Devuan) there may be no /run/user/<uid>."""
        self.make_socket(self.x11 / "X0")
        (self.home / ".Xauthority").write_text("cookie")
        missing = session.missing_variables({}, 2000, self.home, self.runtime_root, self.x11, self.processes)
        self.assertEqual(missing, {"DISPLAY": ":0", "XAUTHORITY": str(self.home / ".Xauthority")})

    def test_set_runtime_folder_is_used(self):
        other = self.base / "other"
        other.mkdir()
        self.make_socket(other / "wayland-3")

        self.assertEqual(self.missing({"XDG_RUNTIME_DIR": str(other)}), {"WAYLAND_DISPLAY": "wayland-3"})

    def test_unreadable_folders_find_nothing(self):
        missing = session.missing_variables(
            {"XDG_RUNTIME_DIR": str(self.base / "gone")}, 1000, self.home, self.runtime_root, self.base / "none", self.base / "none"
        )
        self.assertEqual(missing, {})


class HelpersTest(unittest.TestCase):
    def test_socket_number(self):
        self.assertEqual(session.socket_number(Path("wayland-12"), "wayland-"), 12)
        self.assertIsNone(session.socket_number(Path("wayland-0.lock"), "wayland-"))
        self.assertIsNone(session.socket_number(Path("X0"), "wayland-"))

    def test_cookie_displays(self):
        self.assertEqual(session.cookie_displays(cookie_entry(b"0") + cookie_entry(b"10", b"")), {b"0", b"10"})
        self.assertEqual(session.cookie_displays(cookie_entry(b"", b"localhost.localdomain")), {b""})
        self.assertEqual(session.cookie_displays(b""), set())

    def test_an_unreadable_cookie_file_has_no_displays(self):
        self.assertEqual(session.read_cookie_displays(Path("/nonexistent/Xauthority")), set())

    def test_a_missing_path_accepts_no_connection(self):
        self.assertIs(session.accepts_connection(Path("/nonexistent/socket")), False)

    def test_process_environment(self):
        with tempfile.TemporaryDirectory() as folder:
            process = Path(folder)
            (process / "environ").write_bytes(b"DISPLAY=:0\0EQUATION=a=b\0EMPTY=\0\xff=bad\0")
            self.assertEqual(
                session.process_environment(process), {"DISPLAY": ":0", "EQUATION": "a=b", "EMPTY": "", "\ufffd": "bad"}
            )

        self.assertEqual(session.process_environment(Path("/nonexistent/1")), {})

    def test_session_displays(self):
        with tempfile.TemporaryDirectory() as folder:
            processes = Path(folder)
            environments = {
                "1": b"DISPLAY=:0\0XAUTHORITY=/a\0",
                "2": b"DISPLAY=:0.0\0",
                "3": b"DISPLAY=localhost:10.0\0",
                "4": b"HOME=/home/user\0",
                "self": b"DISPLAY=:7\0",
            }
            for name, environment in environments.items():
                (processes / name).mkdir()
                (processes / name / "environ").write_bytes(environment)

            self.assertEqual(session.session_displays(processes, os.getuid()), {"0": {"/a": 1, None: 1}})
            self.assertEqual(session.session_displays(processes, os.getuid() + 1), {})

        self.assertEqual(session.session_displays(Path("/nonexistent"), os.getuid()), {})

    def test_display_number(self):
        self.assertEqual(session.display_number(":0"), "0")
        self.assertEqual(session.display_number(":12.1"), "12")

    def test_is_socket_of_a_missing_path(self):
        self.assertIs(session.is_socket(Path("/nonexistent/socket")), False)

    def test_default_locations(self):
        self.assertEqual(session.RUNTIME_ROOT, Path("/run/user"))
        self.assertEqual(session.X11_SOCKETS, Path("/tmp/.X11-unix"))
        self.assertEqual(session.PROCESSES, Path("/proc"))


class AttachTest(SessionTestCase):
    def test_completes_the_environment(self):
        found = {"WAYLAND_DISPLAY": "wayland-0", "XDG_RUNTIME_DIR": "/run/user/1000"}
        # With HOME set, Path.home() needs no passwd entry, which a container user may lack
        with mock.patch.dict("os.environ", {"HOME": str(self.home)}, clear=True), mock.patch.object(
            session, "missing_variables", return_value=found
        ) as missing:
            session.attach()
            self.assertEqual(os.environ["WAYLAND_DISPLAY"], "wayland-0")

        environment, uid, home = missing.call_args.args
        self.assertEqual((uid, home), (os.getuid(), self.home))
        self.assertIs(environment, os.environ)

    def test_without_a_session_leaves_the_environment(self):
        with mock.patch.dict("os.environ", {"HOME": "/home/user"}, clear=True), mock.patch.object(
            session, "missing_variables", return_value={}
        ):
            session.attach()
            self.assertEqual(dict(os.environ), {"HOME": "/home/user"})


if __name__ == "__main__":
    unittest.main()
