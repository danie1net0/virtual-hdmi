import errno
import fcntl
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from virtual_monitor import choice, displays, edid

ROOT = Path(__file__).resolve().parent.parent
IPAD = displays.Mode("ipad", 2360, 1640, 60.0, True, False)
WIDE = displays.Mode("wide", 3440, 1440, 59.24, False, True)
# As Mutter lists it without fractional scaling (GNOME on X11): only whole scales
WHOLE_IPAD = displays.Mode("ipad", 2360, 1640, 60.0, True, False, (1.0, 2.0))
# A folder with every character the Desktop Entry spec escapes in Exec, and its escaped form: the same
# as in tests/shell/test_install.sh, so the app and install.sh write the same autostart Exec line
TRICKY_FOLDER = r"""R&D #1 \ say "hi" `x` $HOME 50% it's"""
ESCAPED_TRICKY_FOLDER = r"""R&D #1 \\\\ say \\"hi\\" \\`x\\` \\$HOME 50%% it's"""
WIDE_MODE_JSON = {"connector": "HDMI-1", "mode": "wide", "width": 3440, "height": 1440, "refresh": 59.24, "variable": False, "virtual": False}


def full_disk_fdopen(descriptor, mode):
    """os.fdopen whose file fails to write, as on a full disk."""
    file = REAL_FDOPEN(descriptor, mode)

    def fail(_text):
        raise OSError(errno.ENOSPC, "No space left on device")

    file.write = fail
    return file


REAL_FDOPEN = os.fdopen


class Backend(displays.Backend):
    def __init__(self, edid_connectors=(), others=()):
        self.applied = []
        self.edids = list(edid_connectors)
        self.others = others

    def outputs(self):
        outputs = {"HDMI-1": [IPAD, WIDE]}
        for name in self.others:
            outputs[name] = []

        return outputs

    def edid_connectors(self):
        return self.edids

    def apply(self, change):
        self.applied.append((change.connector, change.mode_id))
        self.last_change = change


class AddingBackend(Backend):
    """A Backend whose display tool adds modes, as xrandr: add_mode lists the mode "added", of the
    timing's size and rate."""

    adds_modes = True

    def __init__(self):
        super().__init__()
        self.added = []

    def outputs(self):
        outputs = super().outputs()
        for _connector, timing in self.added:
            outputs["HDMI-1"].append(displays.Mode("added", timing.width, timing.height, round(timing.refresh, 2), False, False))

        return outputs

    def add_mode(self, connector, timing):
        self.added.append((connector, timing))


class ConfigurationFolderTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        patcher = mock.patch("pathlib.Path.home", return_value=self.home)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_uses_absolute_xdg_config_home(self):
        with mock.patch.dict("os.environ", {"XDG_CONFIG_HOME": "/xdg"}):
            self.assertEqual(choice.configuration_folder(), Path("/xdg"))

    def test_ignores_relative_or_missing_xdg(self):
        for environment in ({"XDG_CONFIG_HOME": "relative"}, {}):
            with self.subTest(environment=environment), mock.patch.dict("os.environ", environment, clear=True):
                self.assertEqual(choice.configuration_folder(), self.home / ".config")

    def test_files(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertEqual(choice.choice_file(), self.home / ".config/virtual-monitor/mode.json")
            self.assertEqual(choice.autostart_file(), self.home / ".config/autostart/virtual-monitor-restore.desktop")
            self.assertEqual(choice.settings_file(), self.home / ".config/virtual-monitor/settings.json")


class SaveLoadTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.configuration_folder = Path(temporary.name) / "configuration"
        self.command_line = None
        patches = [
            mock.patch.dict("os.environ", {"XDG_CONFIG_HOME": str(self.configuration_folder)}),
            mock.patch.object(displays, "command_line_connector", side_effect=lambda: self.command_line),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_launcher_is_the_project_entry_point(self):
        self.assertEqual(choice.LAUNCHER, ROOT / "virtual-monitor.py")
        self.assertTrue(choice.LAUNCHER.is_file())

    def mode_file(self):
        return self.configuration_folder / "virtual-monitor/mode.json"

    def test_save_writes_choice_and_autostart(self):
        choice.save("HDMI-1", WIDE)

        self.assertEqual(json.loads(self.mode_file().read_text()), WIDE_MODE_JSON)
        entry = (self.configuration_folder / "autostart/virtual-monitor-restore.desktop").read_text()
        self.assertEqual(
            entry,
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=Virtual monitor (restore resolution)\n"
            f'Exec=python3 "{choice.LAUNCHER}" --restore\n'
            "NoDisplay=true\n"
            "X-GNOME-Autostart-enabled=true\n",
        )

    def test_autostart_escapes_the_launcher_as_install_sh_does(self):
        launcher = Path("/home/user") / TRICKY_FOLDER / "virtual-monitor/virtual-monitor.py"
        with mock.patch.object(choice, "LAUNCHER", launcher):
            choice.save("HDMI-1", WIDE)

        entry = (self.configuration_folder / "autostart/virtual-monitor-restore.desktop").read_text()
        self.assertEqual(
            entry.splitlines()[3],
            f'Exec=python3 "/home/user/{ESCAPED_TRICKY_FOLDER}/virtual-monitor/virtual-monitor.py" --restore',
        )

    def test_save_creates_a_missing_configuration_folder(self):
        nested = self.configuration_folder / "inside" / "deeper"
        with mock.patch.dict("os.environ", {"XDG_CONFIG_HOME": str(nested)}):
            choice.save("HDMI-1", WIDE)

        self.assertTrue((nested / "virtual-monitor/mode.json").is_file())
        self.assertTrue((nested / "autostart/virtual-monitor-restore.desktop").is_file())

    def test_save_overwrites(self):
        choice.save("HDMI-1", IPAD)
        choice.save("HDMI-1", WIDE)
        self.assertEqual(choice.load(), ("HDMI-1", "wide", (3440, 1440, 59.24, False), False))

    def test_save_notes_the_output_of_the_virtual_monitor(self):
        choice.save("HDMI-A-0", WIDE, True)

        self.assertEqual(json.loads(self.mode_file().read_text()), {**WIDE_MODE_JSON, "connector": "HDMI-A-0", "virtual": True})
        self.assertEqual(choice.load(), ("HDMI-A-0", "wide", (3440, 1440, 59.24, False), True))

    def test_save_notes_a_variable_rate(self):
        choice.save("DP-1", displays.Mode("1920x1080@60.000+vrr", 1920, 1080, 60.0, False, False, (), True))

        self.assertEqual(json.loads(self.mode_file().read_text())["variable"], True)
        self.assertEqual(choice.load(), ("DP-1", "1920x1080@60.000+vrr", (1920, 1080, 60.0, True), False))

    def test_only_true_makes_a_saved_rate_variable(self):
        # A choice saved before the VRR modes has no "variable": its rate is fixed
        self.mode_file().parent.mkdir(parents=True)
        for value in ("yes", 1, None):
            with self.subTest(value=value):
                saved = {"connector": "DP-1", "mode": "m", "width": 1920, "height": 1080, "refresh": 60.0, "variable": value}
                self.mode_file().write_text(json.dumps(saved))
                self.assertEqual(choice.load(), ("DP-1", "m", (1920, 1080, 60.0, False), False))

        self.mode_file().write_text(json.dumps({"connector": "DP-1", "mode": "m", "width": 1920, "height": 1080, "refresh": 60.0}))
        self.assertEqual(choice.load(), ("DP-1", "m", (1920, 1080, 60.0, False), False))

    def test_load_of_a_choice_saved_without_the_size(self):
        self.mode_file().parent.mkdir(parents=True)
        self.mode_file().write_text('{"connector": "HDMI-1", "mode": "wide"}')
        self.assertEqual(choice.load(), ("HDMI-1", "wide", None, False))

    def test_only_true_makes_a_saved_choice_the_virtual_monitors(self):
        self.mode_file().parent.mkdir(parents=True)
        for value in ("yes", 1, None):
            with self.subTest(value=value):
                self.mode_file().write_text(json.dumps({"connector": "HDMI-1", "mode": "wide", "virtual": value}))
                self.assertEqual(choice.load(), ("HDMI-1", "wide", None, False))

    def test_load_without_file(self):
        self.assertIsNone(choice.load())

    def test_load_broken_files(self):
        path = self.configuration_folder / "virtual-monitor/mode.json"
        path.parent.mkdir(parents=True)
        broken = ("{", "[]", '{"connector": "HDMI-1"}', "null", '{"connector": "HDMI-1", "mode": "wide", "width": 3440}')
        for text in broken:
            with self.subTest(text=text):
                path.write_text(text)
                self.assertIsNone(choice.load())


class SettingsTest(SaveLoadTest):
    def settings_path(self):
        return self.configuration_folder / "virtual-monitor/settings.json"

    def test_without_file_there_are_no_settings(self):
        self.assertEqual(choice.load_settings(), {})
        self.assertEqual(choice.size_settings(2360, 1640), {})

    def test_broken_files_count_as_empty(self):
        self.settings_path().parent.mkdir(parents=True)
        for text in ("{", "[]", "null"):
            with self.subTest(text=text):
                self.settings_path().write_text(text)
                self.assertEqual(choice.load_settings(), {})

    def test_size_entry_that_is_not_a_map_counts_as_empty(self):
        self.settings_path().parent.mkdir(parents=True)
        self.settings_path().write_text('{"2360x1640": 1.5}')
        self.assertEqual(choice.size_settings(2360, 1640), {})

    def test_save_setting_keeps_each_size_apart(self):
        choice.save_setting(2360, 1640, "scale", 1.25)
        choice.save_setting(2360, 1640, "other", "kept")
        choice.save_setting(3440, 1440, "scale", 1.0)

        self.assertEqual(
            json.loads(self.settings_path().read_text()),
            {"2360x1640": {"other": "kept", "scale": 1.25}, "3440x1440": {"scale": 1.0}},
        )

    def test_none_removes_the_setting_and_then_the_size(self):
        choice.save_setting(2360, 1640, "scale", 1.25)
        choice.save_setting(2360, 1640, "other", "kept")
        choice.save_setting(2360, 1640, "scale", None)
        self.assertEqual(choice.size_settings(2360, 1640), {"other": "kept"})

        choice.save_setting(2360, 1640, "other", None)
        self.assertEqual(choice.load_settings(), {})

    def test_change_uses_auto_scale_without_settings(self):
        change = choice.change_for("HDMI-1", IPAD)
        self.assertEqual(change, displays.ModeChange("HDMI-1", "ipad", 1.5))
        self.assertEqual(choice.change_for("HDMI-1", WIDE).scale, 1.0)

    def test_change_uses_saved_scale_and_ignores_an_old_rotation(self):
        choice.save_setting(2360, 1640, "scale", 2)
        choice.save_setting(2360, 1640, "rotation", "right")

        change = choice.change_for("HDMI-1", IPAD)
        self.assertEqual(change, displays.ModeChange("HDMI-1", "ipad", 2.0))
        self.assertIsInstance(change.scale, float)

    def test_settings_file_is_indented_and_sorted(self):
        choice.save_setting(2560, 1600, "scale", 1.25)
        choice.save_setting(1920, 1080, "scale", 2.0)

        self.assertEqual(
            choice.settings_file().read_text(),
            '{\n  "1920x1080": {\n    "scale": 2.0\n  },\n  "2560x1600": {\n    "scale": 1.25\n  }\n}',
        )

    def test_a_saved_scale_of_one_or_less_wins_over_the_tablet_default(self):
        for scale in (1.0, 0.5):
            with self.subTest(scale=scale):
                self.assertEqual(choice.saved_scale({"scale": scale}, 2360, 1640), scale)

    def test_chosen_scale_is_a_saved_positive_number(self):
        cases = (
            ({"scale": 1.3}, 1.3),
            ({"scale": 2}, 2.0),
            ({}, None),
            ({"scale": "big"}, None),
            ({"scale": 0}, None),
            ({"scale": -1}, None),
            ({"scale": True}, None),
            ({"scale": False}, None),
            ({"scale": float("nan")}, None),
            ({"scale": float("inf")}, None),
            ({"scale": float("-inf")}, None),
            ({"scale": 10**400}, None),
        )
        for settings, expected in cases:
            with self.subTest(settings=settings):
                self.assertEqual(choice.chosen_scale(settings), expected)

        self.assertIs(type(choice.chosen_scale({"scale": 2})), float)

    def test_a_hand_edited_scale_that_is_not_finite_gives_the_automatic_one(self):
        """json.loads reads NaN, Infinity and 1e999, which no desktop takes."""
        for text in ("NaN", "Infinity", "-Infinity", "1e999", "1" + "0" * 400):
            with self.subTest(text=text):
                choice.settings_file().parent.mkdir(parents=True, exist_ok=True)
                choice.settings_file().write_text('{"2360x1640": {"scale": ' + text + "}}")

                self.assertEqual(choice.wanted_scale(IPAD), 1.5)
                self.assertEqual(choice.change_for("HDMI-1", IPAD), displays.ModeChange("HDMI-1", "ipad", 1.5))

    def test_saved_number_is_a_float_of_a_json_number(self):
        cases = ((2, 2.0), (1.25, 1.25), (True, None), ("2", None), (None, None), (10**400, None))
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(choice.saved_number(value), expected)

        self.assertIs(type(choice.saved_number(2)), float)

    def test_wanted_scale_is_the_saved_one_or_the_automatic_one(self):
        self.assertEqual(choice.wanted_scale(IPAD), 1.5)
        self.assertEqual(choice.wanted_scale(WHOLE_IPAD), 1.5)

        choice.save_setting(2360, 1640, "scale", 1.75)
        self.assertEqual(choice.wanted_scale(WHOLE_IPAD), 1.75)

    def test_supported_choice_is_the_closest_scale_the_mode_supports(self):
        self.assertEqual(choice.supported_choice(WHOLE_IPAD, 1.75), 2.0)
        self.assertEqual(choice.supported_choice(WHOLE_IPAD, 1.25), 1.0)
        self.assertEqual(choice.supported_choice(IPAD, 1.75), 1.75)
        self.assertIsNone(choice.supported_choice(WHOLE_IPAD, None))

    def test_change_ignores_invalid_saved_values(self):
        for scale in ("big", 0, -1, True):
            with self.subTest(scale=scale):
                choice.save_setting(2360, 1640, "scale", scale)
                self.assertEqual(choice.change_for("HDMI-1", IPAD), displays.ModeChange("HDMI-1", "ipad", 1.5))


class AtomicWriteTest(SaveLoadTest):
    def folder(self):
        return self.configuration_folder / "virtual-monitor"

    def test_writes_the_text_in_a_new_folder(self):
        path = self.configuration_folder / "inside" / "deeper" / "file.json"
        choice.write_atomically(path, "first")
        self.assertEqual(path.read_text(), "first")

        choice.write_atomically(path, "second")
        self.assertEqual(path.read_text(), "second")
        self.assertEqual(sorted(os.listdir(path.parent)), ["file.json"])

    def test_a_failed_write_keeps_the_old_settings_and_drops_the_temporary_file(self):
        choice.save_setting(2360, 1640, "scale", 1.25)
        with mock.patch.object(choice.os, "fdopen", full_disk_fdopen):
            with self.assertRaisesRegex(OSError, "No space left on device"):
                choice.save_setting(2360, 1640, "scale", 2.0)

        self.assertEqual(choice.load_settings(), {"2360x1640": {"scale": 1.25}})
        self.assertEqual(sorted(os.listdir(self.folder())), ["settings.json", "settings.lock"])

    def test_a_failed_write_keeps_the_old_choice_and_drops_the_temporary_file(self):
        choice.save("HDMI-1", WIDE)
        with mock.patch.object(choice.os, "fdopen", full_disk_fdopen):
            with self.assertRaisesRegex(OSError, "No space left on device"):
                choice.save("HDMI-1", IPAD)

        self.assertEqual(choice.load(), ("HDMI-1", "wide", (3440, 1440, 59.24, False), False))
        self.assertEqual(sorted(os.listdir(self.folder())), ["mode.json"])

    def test_a_failed_replace_drops_the_temporary_file(self):
        path = self.folder() / "file.json"
        choice.write_atomically(path, "old")
        with mock.patch.object(choice.os, "replace", side_effect=OSError("busy")):
            with self.assertRaisesRegex(OSError, "^busy$"):
                choice.write_atomically(path, "new")

        self.assertEqual(path.read_text(), "old")
        self.assertEqual(sorted(os.listdir(self.folder())), ["file.json"])

    def test_save_setting_waits_for_the_lock_of_another_save(self):
        """The window and the terminal saving at once: the second save waits, so it reads what the first wrote."""
        lock_path = self.folder() / "settings.lock"
        lock_path.parent.mkdir(parents=True)
        saving = threading.Thread(target=choice.save_setting, args=(2360, 1640, "scale", 1.25), daemon=True)
        with open(lock_path, "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_SH)
            saving.start()
            saving.join(0.3)
            self.assertTrue(saving.is_alive())
            self.assertFalse(choice.settings_file().exists())

        saving.join(10)
        self.assertFalse(saving.is_alive())
        self.assertEqual(choice.load_settings(), {"2360x1640": {"scale": 1.25}})

    def test_save_setting_creates_the_folder_of_the_lock(self):
        choice.save_setting(2360, 1640, "scale", 1.25)
        self.assertTrue((self.folder() / "settings.lock").is_file())


class ApplyRestoreTest(SaveLoadTest):
    def test_apply_and_remember_saves_the_choice(self):
        backend = Backend()
        choice.apply_mode(backend, "HDMI-1", WIDE, True)

        self.assertEqual(backend.applied, [("HDMI-1", "wide")])
        self.assertEqual(choice.load(), ("HDMI-1", "wide", (3440, 1440, 59.24, False), False))

    def test_remember_notes_whether_the_output_is_the_virtual_monitors(self):
        # By its EDID on a listed output, or by the name the kernel gives the output of the EDID at this boot
        cases = (
            ((), None, False),
            (("HDMI-1",), None, True),
            (("DP-1",), "HDMI-A-1", False),
            ((), "HDMI-A-1", True),
            ((), "HDMI-A-2", False),
        )
        for edid_connectors, command_line, virtual in cases:
            with self.subTest(edid_connectors=edid_connectors, command_line=command_line):
                self.command_line = command_line
                choice.remember_choice(Backend(edid_connectors, others=["DP-1"]), "HDMI-1", WIDE)

                self.assertEqual(choice.load(), ("HDMI-1", "wide", (3440, 1440, 59.24, False), virtual))

    def test_apply_with_scale_and_remember_notes_the_virtual_monitor(self):
        choice.apply_with_scale(Backend(["HDMI-1"]), "HDMI-1", IPAD, 1.75, True)
        self.assertEqual(choice.load(), ("HDMI-1", "ipad", (2360, 1640, 60.0, False), True))

    def test_apply_without_remember_does_not_save(self):
        backend = Backend()
        choice.apply_mode(backend, "HDMI-1", WIDE, False)

        self.assertEqual(backend.applied, [("HDMI-1", "wide")])
        self.assertIsNone(choice.load())

    def test_apply_failure_saves_nothing(self):
        backend = Backend()
        backend.apply = mock.Mock(side_effect=RuntimeError("refused"))
        with self.assertRaises(RuntimeError):
            choice.apply_mode(backend, "HDMI-1", WIDE, True)

        self.assertIsNone(choice.load())

    def test_apply_passes_the_saved_settings(self):
        choice.save_setting(2360, 1640, "scale", 1.25)
        backend = Backend()
        choice.apply_mode(backend, "HDMI-1", IPAD, False)

        self.assertEqual(backend.last_change, displays.ModeChange("HDMI-1", "ipad", 1.25))

    def test_apply_with_scale_saves_the_scale_and_applies_with_it(self):
        backend = Backend()
        choice.apply_with_scale(backend, "HDMI-1", IPAD, 1.75, True)

        self.assertEqual(backend.last_change, displays.ModeChange("HDMI-1", "ipad", 1.75))
        self.assertEqual(choice.size_settings(2360, 1640), {"scale": 1.75})
        self.assertEqual(choice.load()[:2], ("HDMI-1", "ipad"))

    def test_apply_with_scale_saves_the_scale_the_mode_supports(self):
        # Mutter takes the closest scale it supports: settings.json keeps the one it took
        backend = Backend()
        choice.apply_with_scale(backend, "HDMI-1", WHOLE_IPAD, 1.75, False)

        self.assertEqual(backend.last_change, displays.ModeChange("HDMI-1", "ipad", 2.0))
        self.assertEqual(choice.size_settings(2360, 1640), {"scale": 2.0})

    def test_apply_with_automatic_scale_saves_none_on_a_mode_with_listed_scales(self):
        choice.save_setting(2360, 1640, "scale", 2.0)
        backend = Backend()
        choice.apply_with_scale(backend, "HDMI-1", WHOLE_IPAD, None, False)

        self.assertEqual(choice.size_settings(2360, 1640), {})
        self.assertEqual(backend.last_change, displays.ModeChange("HDMI-1", "ipad", 1.5))

    def test_apply_with_scale_puts_the_old_scale_back_when_refused(self):
        # Mutter on X11 refuses logical monitors of different scales
        for old_settings in ({"scale": 1.25}, {}):
            with self.subTest(old_settings=old_settings):
                choice.save_setting(2360, 1640, "scale", old_settings.get("scale"))
                backend = Backend()
                backend.apply = mock.Mock(side_effect=displays.DisplayError("scales must be identical"))

                with self.assertRaisesRegex(displays.DisplayError, "^scales must be identical$"):
                    choice.apply_with_scale(backend, "HDMI-1", IPAD, 2.0, True)

                self.assertEqual(choice.size_settings(2360, 1640), old_settings)
                self.assertIsNone(choice.load())

    def test_apply_with_scale_without_remember_saves_only_the_scale(self):
        choice.apply_with_scale(Backend(), "HDMI-1", IPAD, 1.75, False)

        self.assertEqual(choice.size_settings(2360, 1640), {"scale": 1.75})
        self.assertIsNone(choice.load())

    def test_apply_with_scale_keeps_the_applied_scale_when_the_choice_cannot_be_saved(self):
        # The desktop already runs at the new scale: putting the old one back would undo it at the next switch
        backend = Backend()
        with mock.patch.object(choice, "save", side_effect=OSError("read-only")):
            with self.assertRaisesRegex(OSError, "^read-only$"):
                choice.apply_with_scale(backend, "HDMI-1", IPAD, 1.75, True)

        self.assertEqual(backend.last_change, displays.ModeChange("HDMI-1", "ipad", 1.75))
        self.assertEqual(choice.size_settings(2360, 1640), {"scale": 1.75})

    def test_restore_reapplies_the_choice(self):
        choice.save("HDMI-1", WIDE)
        backend = Backend()

        choice.restore(backend)
        self.assertEqual(backend.applied, [("HDMI-1", "wide")])

    def test_restore_finds_the_mode_by_size_and_rate_under_a_new_id(self):
        # KScreen numbers its modes by position: after a new EDID the same size has another id
        choice.save("HDMI-1", displays.Mode("ipad", 3440, 1440, 59.24, False, False))
        backend = Backend()

        choice.restore(backend)
        self.assertEqual(backend.applied, [("HDMI-1", "wide")])

    def test_restore_takes_the_closest_rate_of_the_saved_size(self):
        # KScreen gives 59.973 where xrandr gives 59.97, and a new EDID may keep the size at another rate
        slower = displays.Mode("slower", 3440, 1440, 50.0, False, False)
        closest = displays.Mode("closest", 3440, 1440, 59.973, False, False)
        faster = displays.Mode("faster", 3440, 1440, 75.0, False, False)
        backend = Backend()
        backend.outputs = lambda: {"HDMI-1": [IPAD, slower, closest, faster]}
        choice.save("HDMI-1", displays.Mode("saved", 3440, 1440, 59.97, False, False))

        choice.restore(backend)
        self.assertEqual(backend.applied, [("HDMI-1", "closest")])

    def test_restore_keeps_a_variable_or_fixed_rate(self):
        # Mutter lists each mode of a VRR monitor twice, the copy with a variable rate
        fixed = displays.Mode("1920x1080@60.000", 1920, 1080, 60.0, False, False)
        variable = displays.Mode("1920x1080@60.000+vrr", 1920, 1080, 60.0, False, False, (), True)
        for saved, expected in ((fixed, "1920x1080@60.000"), (variable, "1920x1080@60.000+vrr")):
            for listed in ([fixed, variable], [variable, fixed]):
                with self.subTest(saved=saved.id, listed=[mode.id for mode in listed]):
                    backend = Backend()
                    backend.outputs = lambda listed=listed: {"HDMI-1": listed}
                    choice.save("HDMI-1", saved)

                    choice.restore(backend)
                    self.assertEqual(backend.applied, [("HDMI-1", expected)])

    def test_restore_finds_the_connector_under_the_name_of_another_session(self):
        # The Wayland session names the output HDMI-A-1, the X11 session of the same desktop HDMI-1
        choice.save("HDMI-A-1", WIDE)
        backend = Backend()
        backend.outputs = lambda: {"eDP-1": [WIDE], "HDMI-1": [IPAD, WIDE]}

        choice.restore(backend)
        self.assertEqual(backend.applied, [("HDMI-1", "wide")])

    def test_restore_of_the_virtual_monitor_finds_its_output_under_a_driver_name(self):
        # Saved on Wayland as HDMI-A-1; in X11 amdgpu names it HDMI-A-0, and its HDMI-A-1 is another port
        choice.save("HDMI-A-1", WIDE, True)
        backend = Backend(["HDMI-A-0"])
        backend.outputs = lambda: {"DisplayPort-0": [WIDE], "HDMI-A-0": [IPAD, WIDE], "HDMI-A-1": [WIDE]}

        choice.restore(backend)
        self.assertEqual(backend.applied, [("HDMI-A-0", "wide")])

    def test_restore_of_another_output_keeps_its_name(self):
        choice.save("HDMI-A-1", WIDE)
        backend = Backend(["HDMI-A-0"])
        backend.outputs = lambda: {"HDMI-A-0": [IPAD, WIDE], "HDMI-A-1": [WIDE]}

        choice.restore(backend)
        self.assertEqual(backend.applied, [("HDMI-A-1", "wide")])

    def test_restore_of_the_virtual_monitor_it_cannot_find_goes_by_name(self):
        choice.save("HDMI-A-1", WIDE, True)
        backend = Backend()
        backend.outputs = lambda: {"DP-1": [WIDE], "HDMI-1": [IPAD, WIDE]}

        choice.restore(backend)
        self.assertEqual(backend.applied, [("HDMI-1", "wide")])

    def test_restore_of_the_virtual_monitor_ignores_an_edid_on_an_output_not_listed(self):
        # kwin_x11: xrandr reads the EDID of an output that KScreen leaves out because it is off
        self.command_line = "HDMI-A-1"
        choice.save("HDMI-A-0", WIDE, True)
        backend = Backend(["HDMI-A-0"], others=["DP-1"])

        choice.restore(backend)
        self.assertEqual(backend.applied, [("HDMI-1", "wide")])

    def test_restore_keeps_a_connector_no_output_matches(self):
        choice.save("DP-2", WIDE)
        with self.assertRaisesRegex(displays.DisplayError, "^DP-2 no longer lists the remembered mode wide$"):
            choice.restore(Backend())

        self.assertEqual(choice.remembered_connector(Backend(), "DP-2", False), "DP-2")
        self.assertEqual(choice.remembered_connector(Backend(), "HDMI-1", False), "HDMI-1")
        self.assertEqual(choice.remembered_connector(Backend(["HDMI-1"]), "DP-2", True), "HDMI-1")

    def test_restore_of_a_choice_saved_without_the_size_uses_the_id(self):
        self.mode_file().parent.mkdir(parents=True)
        self.mode_file().write_text('{"connector": "HDMI-1", "mode": "wide"}')
        backend = Backend()

        choice.restore(backend)
        self.assertEqual(backend.applied, [("HDMI-1", "wide")])

    def test_restore_adds_a_size_xrandr_forgot_back(self):
        # xrandr forgets a mode it added when the X server ends, at the next login
        choice.save("HDMI-1", displays.Mode("2880x1800@56.30", 2880, 1800, 56.30, False, False))
        backend = AddingBackend()

        choice.restore(backend)
        self.assertEqual(backend.added, [("HDMI-1", edid.best_safe_timing(2880, 1800, 56.30))])
        self.assertEqual(backend.applied, [("HDMI-1", "added")])

    def test_restore_does_not_add_a_size_beyond_an_edid(self):
        choice.save("HDMI-1", displays.Mode("9000x9000@60.00", 9000, 9000, 60.0, False, False))
        backend = AddingBackend()

        with self.assertRaisesRegex(displays.DisplayError, "^HDMI-1 no longer lists the remembered mode"):
            choice.restore(backend)

        self.assertEqual(backend.added, [])

    def test_restore_of_a_choice_without_size_adds_nothing(self):
        self.save_any({"connector": "HDMI-1", "mode": "gone"})
        backend = AddingBackend()

        with self.assertRaisesRegex(displays.DisplayError, "^HDMI-1 no longer lists the remembered mode gone$"):
            choice.restore(backend)

        self.assertEqual(backend.added, [])

    def test_restore_of_a_mode_the_output_no_longer_lists_fails(self):
        for saved in (displays.Mode("wide", 1280, 1024, 59.24, False, False), {"connector": "HDMI-1", "mode": "gone"}):
            with self.subTest(saved=saved):
                self.save_any(saved)
                backend = Backend()

                with self.assertRaisesRegex(displays.DisplayError, "^HDMI-1 no longer lists the remembered mode"):
                    choice.restore(backend)

                self.assertEqual(backend.applied, [])

    def save_any(self, saved):
        """Saves a Mode as the app does, or writes a mode.json of an older version."""
        if isinstance(saved, displays.Mode):
            choice.save("HDMI-1", saved)
            return

        self.mode_file().parent.mkdir(parents=True, exist_ok=True)
        self.mode_file().write_text(json.dumps(saved))

    def test_restore_failure_names_the_mode(self):
        choice.save("HDMI-1", displays.Mode("gone", 1, 1, 1.0, False, False))
        with self.assertRaisesRegex(displays.DisplayError, "^HDMI-1 no longer lists the remembered mode gone$"):
            choice.restore(Backend())

    def test_restore_uses_the_saved_settings(self):
        choice.save("HDMI-1", IPAD)
        choice.save_setting(2360, 1640, "scale", 1.25)
        backend = Backend()
        choice.restore(backend)

        self.assertEqual(backend.last_change, displays.ModeChange("HDMI-1", "ipad", 1.25))

    def test_restore_without_choice(self):
        backend = Backend()
        choice.restore(backend)
        self.assertEqual(backend.applied, [])


if __name__ == "__main__":
    unittest.main()
