"""Tests of tests/compositors/install.sh, which installs what a compositor session needs."""

import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FOLDER = ROOT / "tests" / "compositors"
SCRIPT = FOLDER / "install.sh"
XORG = "xserver-xorg-core xserver-xorg-video-dummy x11-xserver-utils"
PACKAGES = {
    "x11": f"python3 {XORG}",
    "gnome": "python3 python3-gi gir1.2-glib-2.0 dbus mutter xvfb libglib2.0-bin",
    "cinnamon": f"python3 python3-gi gir1.2-glib-2.0 dbus muffin cinnamon-settings-daemon libglib2.0-bin {XORG}",
    "kde": "python3 dbus kwin-wayland libkscreen-bin qt6-wayland wlr-randr",
    "sway": "python3 sway wlr-randr xwayland x11-xserver-utils libkscreen-bin qt6-wayland",
}
# The dummy driver has no EDID: the ranges of the monitor let it offer its whole list of modes
XORG_CONFIGURATION = """\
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
"""
# Each records its call; id answers as root, or as the user of FAKE_UID, and knows tester unless
# TESTER_MISSING is set
STUBS = {
    "apt-get": "exit 0",
    "useradd": "exit 0",
    "id": '[ "$1" != -u ] || { echo "${FAKE_UID:-0}"; exit 0; }\n[ -z "${TESTER_MISSING:-}" ]',
}


class SystemTest(unittest.TestCase):
    """A system under a temporary root, a container unless a test removes /.dockerenv, where
    apt-get, useradd and id are stubs."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "root"
        self.stubs = Path(temporary.name) / "stubs"
        self.calls = Path(temporary.name) / "calls"
        for folder in (self.stubs, self.root / "usr" / "bin", self.root / "usr" / "local" / "bin"):
            folder.mkdir(parents=True)

        (self.root / ".dockerenv").write_text("")
        (self.root / "usr" / "bin" / "kwin_wayland").write_text("kwin\n")
        self.calls.write_text("")
        for name, body in STUBS.items():
            self.stub(name, body)

    def stub(self, name, body):
        path = self.stubs / name
        path.write_text(f'#!/bin/sh\necho "{name} $*" >> "{self.calls}"\n{body}\n')
        path.chmod(stat.S_IRWXU)

    def install(self, *arguments, **variables):
        """(status, output, errors) of install.sh with arguments, and with variables set."""
        environment = {"PATH": f"{self.stubs}{os.pathsep}{os.environ['PATH']}", "ROOT": str(self.root), **variables}
        run = subprocess.run(["bash", SCRIPT, *arguments], env=environment, capture_output=True, text=True, check=False)
        return run.returncode, run.stdout, run.stderr

    def install_anew(self, session, **variables):
        """install(session) with no mark there, as on plain Debian, whatever a run before left."""
        self.mark().unlink(missing_ok=True)
        return self.install(session, **variables)

    def called(self):
        return self.calls.read_text().splitlines()

    def mark(self):
        return self.root / "var" / "lib" / "virtual-monitor-compositors"


class RefusalTest(SystemTest):
    USAGE = "Usage: bash tests/compositors/install.sh x11|gnome|cinnamon|kde|sway\n"

    def test_no_session_shows_the_usage(self):
        self.assertEqual(self.install(), (2, "", self.USAGE))
        self.assertEqual(self.called(), [])

    def test_an_unknown_session_shows_the_usage(self):
        self.assertEqual(self.install("cosmic"), (2, "", self.USAGE))
        self.assertEqual(self.called(), [])

    def test_refuses_to_run_outside_a_container(self):
        (self.root / ".dockerenv").unlink()
        self.assertEqual(
            self.install("sway"), (1, "", "install.sh (sway): run it in a container: it changes the system\n")
        )
        self.assertEqual(self.called(), [])

    def test_a_podman_container_counts_as_a_container(self):
        (self.root / ".dockerenv").unlink()
        (self.root / "run").mkdir()
        (self.root / "run" / ".containerenv").write_text("")
        self.assertEqual(self.install("sway")[0], 0)

    def test_an_image_build_which_sets_container_counts_as_a_container(self):
        (self.root / ".dockerenv").unlink()
        self.assertEqual(self.install("sway", container="docker")[0], 0)

    def test_refuses_to_run_as_a_regular_user(self):
        self.assertEqual(
            self.install("sway", FAKE_UID="1000"), (1, "", "install.sh (sway): run it as root: it installs packages\n")
        )
        self.assertEqual(self.called(), ["id -u"])


class InstallTest(SystemTest):
    def test_installs_the_packages_of_each_session(self):
        for session, packages in PACKAGES.items():
            with self.subTest(session=session):
                self.calls.write_text("")
                self.assertEqual(self.install_anew(session), (0, f"Installing what the {session} session needs.\n", ""))
                self.assertEqual(
                    self.called(),
                    [
                        "id -u",
                        "apt-get -o Acquire::Retries=3 update -qq",
                        f"apt-get -o Acquire::Retries=3 install -qq -y --no-install-recommends {packages}",
                        "id tester",
                    ],
                )

    def test_the_sessions_on_xorg_get_the_dummy_driver_with_every_mode(self):
        configuration = self.root / "etc" / "X11" / "xorg.conf.d" / "10-dummy.conf"
        for session in ("x11", "cinnamon"):
            with self.subTest(session=session):
                configuration.unlink(missing_ok=True)
                self.install_anew(session)
                self.assertEqual(configuration.read_text(), XORG_CONFIGURATION)

    def test_only_the_sessions_on_xorg_get_its_configuration(self):
        for session in ("gnome", "kde", "sway"):
            with self.subTest(session=session):
                self.install_anew(session)
                self.assertFalse((self.root / "etc").exists())

    def test_kde_gets_a_copy_of_kwin_which_has_no_file_capabilities(self):
        self.install("kde")
        self.assertEqual((self.root / "usr" / "local" / "bin" / "kwin_wayland").read_text(), "kwin\n")

    def test_only_kde_gets_the_copy_of_kwin(self):
        for session in ("x11", "gnome", "cinnamon", "sway"):
            with self.subTest(session=session):
                self.install_anew(session)
                self.assertEqual(list((self.root / "usr" / "local" / "bin").iterdir()), [])

    def test_adds_the_user_tester_where_there_is_none(self):
        self.install("sway", TESTER_MISSING="1")
        self.assertEqual(self.called()[-2:], ["id tester", "useradd --create-home tester"])

    def test_a_failing_installation_stops_and_leaves_no_mark(self):
        self.stub("apt-get", '[ "$3" != install ]')
        status, _output, _errors = self.install("sway")
        self.assertEqual(status, 1)
        self.assertEqual(self.called()[-1].split()[:4], ["apt-get", "-o", "Acquire::Retries=3", "install"])
        self.assertFalse(self.mark().exists())


class MarkTest(SystemTest):
    def test_the_mark_holds_the_session_and_the_checksum_of_the_script(self):
        self.install("sway")
        checksum = subprocess.run(["cksum"], input=SCRIPT.read_bytes(), capture_output=True, check=True).stdout
        self.assertEqual(self.mark().read_text(), f"sway {checksum.decode()}")

    def test_with_its_own_mark_it_installs_nothing(self):
        self.install("sway")
        self.calls.write_text("")
        self.assertEqual(self.install("sway"), (0, "The sway session is installed already.\n", ""))
        self.assertEqual(self.called(), ["id -u"])

    def test_the_mark_of_another_session_installs(self):
        self.install("sway")
        self.calls.write_text("")
        self.assertEqual(self.install("kde")[1], "Installing what the kde session needs.\n")
        self.assertEqual(self.mark().read_text().split()[0], "kde")

    def test_the_mark_of_an_older_script_installs(self):
        self.install("sway")
        current = self.mark().read_text()
        self.mark().write_text("sway 1 2\n")
        self.assertEqual(self.install("sway")[1], "Installing what the sway session needs.\n")
        self.assertEqual(self.mark().read_text(), current)


if __name__ == "__main__":
    unittest.main()
