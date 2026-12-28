import contextlib
import importlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import fake_gi

fake_gi.install()

from virtual_monitor import choice, displays, edid, edid_setup  # noqa: E402
from virtual_monitor import window as window_module  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
# What pkexec prints when the password prompt is dismissed (status 126) and when authorization fails (127)
PKEXEC_DISMISSED = "Error executing command as another user: Request dismissed\n"
PKEXEC_NOT_AUTHORIZED = "Error executing command as another user: Not authorized\n\nThis incident has been reported.\n"
# What pkexec prints, with status 127, when no polkit authentication agent runs: in a graphical session,
# and in one started from a terminal, where it tries a textual agent
PKEXEC_NO_AGENT = "Error executing command as another user: No authentication agent found.\n"
PKEXEC_NO_TEXTUAL_AGENT = (
    "Error creating textual authentication agent: Error opening current controlling terminal for the process "
    "(`/dev/tty'): No such device or address\n"
)


# The scales Mutter lists for a mode: only whole ones without fractional scaling (GNOME on X11), and
# quarter steps nudged so the logical size stays whole with it (1.75 is 1.7391 at 1920x1080)
WHOLE_SCALES = (1.0, 2.0)
FRACTIONAL_SCALES = (1.0, 1.25, 1.5, 1.7391304347826086, 2.0)


def mode(mode_id, width, height, refresh, current=False, preferred=False, scales=(), variable_rate=False):
    return displays.Mode(mode_id, width, height, refresh, current, preferred, scales, variable_rate)


class Backend(displays.Backend):
    name = "X11 (xrandr)"

    def __init__(self, outputs):
        self._outputs = outputs
        self.applied = []
        self.changes = []
        self.error = None

    def outputs(self):
        return self._outputs

    def apply(self, change):
        if self.error:
            raise self.error

        self.applied.append((change.connector, change.mode_id))
        self.changes.append(change)


def toast_titles(window):
    return [toast.constructor_properties["title"] for toast in window.toasts.toasts]


def shown_toasts(window):
    """The toasts as libadwaita shows them, which may differ from their titles: see fake_gi.shown_text."""
    return [toast.shown_title() for toast in window.toasts.toasts]


def reports():
    """The messages the window reported in a dialog with only OK (Window.report), as libadwaita shows them."""
    return [dialog.shown_body() for dialog in fake_gi.AlertDialog.created if dialog.responses == [("close", "OK")]]


def questions():
    """The dialogs that ask something (Keep this resolution?, Restart now?), unlike reports."""
    return [dialog for dialog in fake_gi.AlertDialog.created if dialog.responses != [("close", "OK")]]


def messages(window):
    """Everything the window told the user: its toasts, then its reports."""
    return toast_titles(window) + reports()


def widgets_under(widget):
    """widget and every widget under it, in the window's tree."""
    found = [widget]
    children = [*widget.children, *widget.suffixes, *widget.top_bars]
    children.extend(child for child in (widget.child, widget.content, widget.constructor_properties.get("child")) if child is not None)
    for child in children:
        found.extend(widgets_under(child))

    return found


def titles(widgets):
    return [widget.constructor_properties.get("title") for widget in widgets]


class WindowTestCase(unittest.TestCase):
    def setUp(self):
        fake_gi.install()
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.temporary = Path(temporary.name)
        self.backend = Backend(
            {
                "HDMI-1": [
                    mode("3440x1440@59.24", 3440, 1440, 59.24, preferred=True),
                    mode("2560x1080@59.98", 2560, 1080, 59.98, current=True),
                ]
            }
        )
        self.command_line = "HDMI-A-1"
        self.output = "HDMI-A-1"
        self.virtual_output = None
        self.installed = self.temporary / "installed.bin"
        patches = [
            mock.patch.object(edid, "INSTALLED", self.installed),
            mock.patch.dict("os.environ", {"XDG_CONFIG_HOME": str(self.temporary / "configuration")}),
            mock.patch.object(displays, "detect", side_effect=lambda: self.backend),
            mock.patch.object(displays, "command_line_connector", side_effect=lambda: self.command_line),
            mock.patch.object(edid_setup, "target_output", side_effect=lambda: self.output),
            # Not the outputs of the machine that runs the tests
            mock.patch.object(edid_setup, "current_timings", return_value=[]),
            mock.patch.object(edid_setup, "virtual_output", side_effect=lambda *_arguments: self.virtual_output),
            mock.patch("tempfile.mkdtemp", side_effect=self.make_temporary_folder),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

        self.application = fake_gi.Adw.Application("test")

    def make_temporary_folder(self, prefix):
        made = len(list(self.temporary.glob(f"{prefix}folder*")))
        path = self.temporary / f"{prefix}folder{made}"
        path.mkdir()
        return str(path)

    def window(self):
        return window_module.Window(self.application)


class WindowGroupsTest(WindowTestCase):
    def test_each_group_holds_its_rows(self):
        window = self.window()

        status = window.build_status()
        current = window.build_current()

        self.assertEqual(status.children, [window.display_row, window.edid_row])
        self.assertEqual(current.children, [window.scale_row])

    def test_refresh_forgets_a_current_mode_that_is_gone(self):
        window = self.window()
        self.assertEqual(window.current.id, "2560x1080@59.98")

        self.backend._outputs = {"HDMI-1": [mode("3440x1440@59.24", 3440, 1440, 59.24)]}
        window.refresh()

        self.assertIsNone(window.current)

    def test_refresh_when_the_display_tool_fails_says_so_and_shows_no_modes(self):
        window = self.window()
        with mock.patch.object(self.backend, "outputs", side_effect=displays.DisplayError("xrandr timed out")):
            window.refresh()

        self.assertEqual(window.mode_rows, [])
        self.assertIsNone(window.current)
        self.assertEqual(reports()[-1], "Failed: xrandr timed out")

    def test_refresh_when_dbus_fails_says_so(self):
        # Mutter raises GLib.Error, not DisplayError, while gnome-shell restarts
        window = self.window()
        with mock.patch.object(self.backend, "outputs", side_effect=RuntimeError("GDBus.Error: no reply")):
            window.refresh()

        self.assertEqual(window.mode_rows, [])
        self.assertEqual(reports()[-1], "Failed: GDBus.Error: no reply")

    def test_a_scale_change_while_the_display_tool_fails_keeps_the_known_mode(self):
        window = self.window()
        with mock.patch.object(self.backend, "outputs", side_effect=displays.DisplayError("xrandr timed out")):
            self.assertEqual(window.mode_on_screen().id, "2560x1080@59.98")

        self.assertEqual(reports()[-1], "Failed: xrandr timed out")

    def test_starts_with_no_switch_waiting_and_not_syncing(self):
        # Without a current mode, sync_current never sets syncing itself
        self.backend._outputs = {"HDMI-1": [mode("3440x1440@59.24", 3440, 1440, 59.24)]}
        window = self.window()

        self.assertIsNone(window.pending)
        self.assertIsNone(window.waiting_size)
        self.assertIs(window.running_script, False)
        self.assertIs(window.syncing, False)


class ModuleTest(unittest.TestCase):
    def test_the_launcher_is_named_after_the_application_id(self):
        # Wayland docks match the window to its launcher by this name; a mismatch shows a generic icon
        install = (Path(__file__).parent.parent / "install.sh").read_text()
        self.assertIn(f'APPLICATION_ID="{window_module.APPLICATION_ID}"', install)
        self.assertIn('LAUNCHER="$DATA/applications/$APPLICATION_ID.desktop"', install)

    def test_install_readmes_and_pages_ask_for_the_libadwaita_the_window_needs(self):
        version = window_module.ADWAITA_MINOR_VERSION
        install = (ROOT / "install.sh").read_text()
        self.assertIn(f"Adw.get_minor_version() < {version})", install)
        self.assertIn(f"libadwaita 1.{version} or newer", install)
        self.assertIn(f"libadwaita 1.{version} or newer", (ROOT / "README.md").read_text())
        self.assertIn(f"libadwaita 1.{version} ou mais nova", (ROOT / "README.pt-BR.md").read_text())
        self.assertIn(f"libadwaita 1.{version} or newer", (ROOT / "site/index.html").read_text())
        self.assertIn(f"libadwaita 1.{version} ou mais nova", (ROOT / "site/pt-BR/index.html").read_text())

    def test_countdown_text(self):
        self.assertEqual(window_module.countdown_text(15), "Going back to the previous resolution in 15 s.")

    def test_requires_gtk4_and_libadwaita(self):
        fake_gi.install()
        fake_gi.gi.versions.clear()
        importlib.reload(window_module)

        self.assertEqual(fake_gi.gi.versions, {"Gtk": "4.0", "Adw": "1"})

    def test_install_script_ships_with_the_app(self):
        self.assertEqual(edid_setup.INSTALL_SCRIPT, ROOT / "scripts" / "install-edid.sh")
        self.assertTrue(edid_setup.INSTALL_SCRIPT.is_file())


class LayoutTest(WindowTestCase):
    def test_window_properties(self):
        window = self.window()
        properties = window.constructor_properties

        self.assertIs(properties["application"], self.application)
        self.assertEqual((properties["title"], properties["default_width"], properties["default_height"]), ("Virtual monitor", 520, 840))

    def test_main_page_has_status_and_resolution(self):
        window = self.window()
        main, edid_page = window.navigation.children
        view = main.constructor_properties["child"]

        self.assertIs(window.content, window.toasts)
        self.assertIs(window.toasts.child, window.navigation)
        self.assertEqual((main.constructor_properties["title"], main.constructor_properties["tag"]), ("Virtual monitor", "main"))
        self.assertEqual(len(view.top_bars), 1)
        self.assertEqual(titles(view.content.children), ["Status", "Current mode", "Resolution", "Other size"])
        self.assertIs(edid_page, window.edid_page)
        self.assertEqual(window.navigation.pushed, [])

    def test_edid_page_has_its_own_header(self):
        window = self.window()
        view = window.edid_page.constructor_properties["child"]
        (group,) = view.content.children

        self.assertEqual((window.edid_page.constructor_properties["title"], window.edid_page.constructor_properties["tag"]), ("Virtual EDID", "edid"))
        self.assertEqual(len(view.top_bars), 1)
        self.assertEqual(group.constructor_properties, {"description": window_module.EDID_HELP})
        self.assertEqual(group.children[0], window.modes_entry)
        self.assertIs(group.children[1], window.timings_row)
        self.assertEqual(group.children[2].suffixes, [window.install_button])

    def test_edid_row_opens_the_edid_page(self):
        window = self.window()
        window.edid_row.emit("activated")

        self.assertTrue(window.edid_row.activatable)
        self.assertEqual([suffix.constructor_properties.get("icon_name") for suffix in window.edid_row.suffixes], ["go-next-symbolic"])
        self.assertEqual(window.navigation.pushed, [window.edid_page])

    def test_status_rows(self):
        window = self.window()
        display, edid_row = window.display_row.constructor_properties, window.edid_row.constructor_properties

        self.assertEqual((display["title"], edid_row["title"]), ("Display", "Virtual EDID"))
        self.assertEqual(window.display_row.subtitle, "X11 (xrandr) · HDMI-1")
        self.assertEqual(window.edid_row.subtitle, "active at boot (HDMI-A-1)")

    def test_status_without_session_or_edid(self):
        self.backend = None
        self.command_line = None
        window = self.window()

        self.assertIsNone(window.connector)
        self.assertEqual(window.display_row.subtitle, "unsupported video environment")
        self.assertEqual(window.edid_row.subtitle, "not configured at this boot")
        self.assertEqual(window.mode_rows, [])
        self.assertEqual(messages(window), [])

    def test_opens_when_the_display_tool_fails_to_list_the_outputs(self):
        # Mutter raises GLib.Error, not DisplayError, while gnome-shell restarts
        with mock.patch.object(self.backend, "outputs", side_effect=RuntimeError("GDBus.Error: no reply")):
            window = self.window()

        self.assertIsNone(window.connector)
        self.assertEqual(window.display_row.subtitle, "X11 (xrandr) · no monitor found")
        self.assertEqual(window.mode_rows, [])
        self.assertEqual(reports(), ["Failed: GDBus.Error: no reply"])

    def test_opens_on_the_virtual_monitor_when_its_edid_cannot_be_read(self):
        self.backend._outputs = {"DP-1": [], **self.backend._outputs}
        with mock.patch.object(self.backend, "edid_connectors", side_effect=RuntimeError("GDBus.Error: no reply")):
            window = self.window()

        self.assertEqual(window.connector, "HDMI-1")
        self.assertEqual(messages(window), [])

    def test_session_without_monitor(self):
        self.backend = Backend({})
        window = self.window()

        self.assertEqual(window.display_row.subtitle, "X11 (xrandr) · no monitor found")
        self.assertEqual(window.mode_rows, [])

    def test_mode_rows(self):
        window = self.window()
        preferred, current = window.mode_rows

        self.assertEqual((preferred.constructor_properties["title"], preferred.constructor_properties["subtitle"]), ("3440×1440", "59.24 Hz"))
        self.assertTrue(preferred.activatable)
        self.assertEqual([suffix.constructor_properties.get("label") for suffix in preferred.suffixes], ["default of the EDID"])
        self.assertEqual(preferred.suffixes[0].css_classes, ["dim-label"])
        self.assertEqual([suffix.constructor_properties.get("icon_name") for suffix in current.suffixes], ["object-select-symbolic"])
        self.assertEqual(window.modes_group.children, [window.remember, preferred, current])

    def test_remember_is_on_by_default(self):
        self.assertTrue(self.window().remember.get_active())

    def test_edid_defaults(self):
        window = self.window()
        self.assertEqual(window.modes_entry.get_text(), "3440x1440@312 2560x1080@216 3008x1260@241.5 2360x1640@297")
        self.assertIn("suggested-action", window.install_button.css_classes)
        self.assertEqual(window.install_button.label, "Install")
        self.assertTrue(window.install_button.sensitive)

    def test_installed_edid_disables_install(self):
        self.installed.write_bytes(edid.generate(list(edid.DEFAULT_MODES))[1])
        window = self.window()

        self.assertEqual(window.install_button.label, "Installed")
        self.assertFalse(window.install_button.sensitive)

    def test_editing_the_modes_enables_install_again(self):
        self.installed.write_bytes(edid.generate(list(edid.DEFAULT_MODES))[1])
        window = self.window()
        window.modes_entry.set_text("1920x1080@148.5")
        window.modes_entry.emit("changed")

        self.assertEqual(window.install_button.label, "Install")
        self.assertTrue(window.install_button.sensitive)

    def test_timings_preview_follows_the_modes(self):
        window = self.window()
        self.assertEqual(window.timings_row.constructor_properties["title"], "Timings")
        self.assertIn("property", window.timings_row.css_classes)
        self.assertEqual(
            window.timings_row.subtitle,
            "\n".join(timing.label() for timing in edid.generate(list(edid.DEFAULT_MODES))[0]),
        )

        window.modes_entry.set_text("2360x1640")
        window.modes_entry.emit("changed")
        self.assertEqual(window.timings_row.subtitle, "2360x1640 @ 297 MHz = 60.01 Hz")

        window.modes_entry.set_text("100x100")
        window.modes_entry.emit("changed")
        self.assertEqual(window.timings_row.subtitle, "Invalid: No safe clock fits 100x100 at 60 Hz")

    def test_refresh_replaces_mode_rows(self):
        window = self.window()
        old = list(window.mode_rows)
        self.backend._outputs = {"HDMI-1": [mode("1920x1080@60.00", 1920, 1080, 60.0, current=True)]}
        window.refresh()

        self.assertEqual(len(window.mode_rows), 1)
        for row in old:
            self.assertNotIn(row, window.modes_group.children)

        self.assertEqual(window.modes_group.children, [window.remember, window.mode_rows[0]])


class CurrentModeTest(WindowTestCase):
    def test_rows_show_the_current_mode_settings(self):
        window = self.window()

        self.assertEqual(window.current.id, "2560x1080@59.98")
        self.assertEqual(window.scale_row.constructor_properties["title"], "Scale")
        self.assertEqual(window.scale_row.constructor_properties["model"].strings, [label for label, _value in window_module.SCALES])
        self.assertEqual(window.scale_row.selected, 0)
        self.assertFalse(hasattr(window, "rotation_row"))
        self.assertEqual(window.scale_row.subtitle, "100% at 2560×1080")
        self.assertTrue(window.scale_row.sensitive)
        self.assertEqual(self.backend.applied, [])

    def test_rows_show_saved_settings_without_applying(self):
        choice.save_setting(2560, 1080, "scale", 1.25)
        window = self.window()

        self.assertEqual(window.scale_row.selected, 2)
        self.assertEqual(window.scale_row.subtitle, "125% at 2560×1080")
        self.assertEqual(self.backend.applied, [])

    def test_rows_are_off_without_current_mode(self):
        self.backend._outputs = {"HDMI-1": [mode("1920x1080@60.00", 1920, 1080, 60.0)]}
        window = self.window()

        self.assertIsNone(window.current)
        self.assertFalse(window.scale_row.sensitive)
        self.assertEqual(window.scale_row.subtitle, "no current mode")

    def test_changing_the_scale_saves_it_and_applies_again(self):
        window = self.window()
        window.scale_row.set_selected(3)

        self.assertEqual(choice.size_settings(2560, 1080), {"scale": 1.5})
        self.assertEqual(self.backend.changes, [displays.ModeChange("HDMI-1", "2560x1080@59.98", 1.5)])
        self.assertEqual(choice.load()[:2], ("HDMI-1", "2560x1080@59.98"))

    def test_a_scale_that_cannot_be_saved_says_so_and_applies_nothing(self):
        window = self.window()
        with mock.patch.object(choice, "save_setting", side_effect=PermissionError("settings.json: read-only")):
            window.scale_row.set_selected(3)

        self.assertEqual(reports()[-1], "Failed: settings.json: read-only")
        self.assertEqual(self.backend.changes, [])

    def test_a_scale_the_display_refuses_keeps_the_old_one(self):
        # Mutter on X11 refuses logical monitors of different scales
        choice.save_setting(2560, 1080, "scale", 1.25)
        window = self.window()
        self.backend.error = displays.DisplayError("Logical monitor scales must be identical")
        window.scale_row.set_selected(5)

        self.assertEqual(reports()[-1], "Failed: Logical monitor scales must be identical")
        self.assertEqual(choice.size_settings(2560, 1080), {"scale": 1.25})
        self.assertEqual(window.scale_row.selected, 2)
        self.assertEqual(window.scale_row.subtitle, "125% at 2560×1080")
        self.assertFalse(window.syncing)
        self.assertIsNone(choice.load())
        self.assertEqual(fake_gi.GLib.timeouts, [])

    def test_a_scale_without_a_current_mode_does_nothing(self):
        window = self.window()
        self.backend._outputs = {"HDMI-1": [mode("1920x1080@60.00", 1920, 1080, 60.0)]}
        window.refresh()
        window.apply_scale(1.5)

        self.assertEqual(messages(window), [])
        self.assertEqual(self.backend.changes, [])
        self.assertEqual(choice.load_settings(), {})

    def test_an_applied_scale_refreshes_the_list(self):
        window = self.window()
        window.scale_row.set_selected(3)

        self.assertEqual(fake_gi.GLib.timeouts, [(600, window.refresh_once)])

    def test_automatic_scale_removes_the_saved_one(self):
        choice.save_setting(2560, 1080, "scale", 2.0)
        window = self.window()
        window.scale_row.set_selected(0)

        self.assertEqual(choice.size_settings(2560, 1080), {})
        self.assertEqual(self.backend.changes[-1].scale, 1.0)

    def test_changing_the_scale_without_remembering_keeps_no_choice(self):
        window = self.window()
        window.remember.set_active(False)
        window.scale_row.set_selected(4)

        self.assertEqual(choice.size_settings(2560, 1080), {"scale": 1.75})
        self.assertEqual(self.backend.changes[-1].scale, 1.75)
        self.assertIsNone(choice.load())

    def test_setting_applies_to_the_mode_switched_by_another_app(self):
        window = self.window()
        self.backend._outputs = {
            "HDMI-1": [
                mode("3440x1440@59.24", 3440, 1440, 59.24, current=True),
                mode("2560x1080@59.98", 2560, 1080, 59.98),
            ]
        }
        window.scale_row.set_selected(2)

        self.assertEqual(choice.size_settings(3440, 1440), {"scale": 1.25})
        self.assertEqual(choice.size_settings(2560, 1080), {})
        self.assertEqual(self.backend.changes[-1], displays.ModeChange("HDMI-1", "3440x1440@59.24", 1.25))

    def test_setting_keeps_the_known_mode_when_none_is_current_now(self):
        window = self.window()
        self.backend._outputs = {"HDMI-1": [mode("2560x1080@59.98", 2560, 1080, 59.98)]}
        window.scale_row.set_selected(2)

        self.assertEqual(choice.size_settings(2560, 1080), {"scale": 1.25})
        self.assertEqual(self.backend.changes[-1].mode_id, "2560x1080@59.98")

    def test_failed_setting_change_keeps_the_choice_unsaved(self):
        window = self.window()
        self.backend.error = RuntimeError("refused")
        window.scale_row.set_selected(2)

        self.assertEqual(reports()[-1], "Failed: refused")
        self.assertIsNone(choice.load())

    def test_apply_says_whether_the_mode_took(self):
        window = self.window()
        current = mode("2560x1080@59.98", 2560, 1080, 59.98)
        self.assertIs(window.apply(current), True)

        self.backend.error = RuntimeError("refused")
        self.assertIs(window.apply(current), False)

    def test_setting_without_current_mode_does_nothing(self):
        self.backend._outputs = {"HDMI-1": [mode("1920x1080@60.00", 1920, 1080, 60.0)]}
        window = self.window()
        window.scale_row.set_selected(2)

        self.assertEqual(choice.load_settings(), {})
        self.assertEqual(self.backend.applied, [])

    def test_a_scale_not_in_the_list_shows_as_its_own_choice(self):
        # virtual-monitor --scale 1.3 saves a scale the row does not offer
        choice.save_setting(2560, 1080, "scale", 1.3)
        window = self.window()
        labels = [label for label, _value in window_module.SCALES]

        self.assertEqual(window.scale_row.model.strings, [*labels, "130%"])
        self.assertEqual(window.scale_row.selected, len(labels))
        self.assertEqual(window.scale_row.subtitle, "130% at 2560×1080")
        self.assertEqual(self.backend.applied, [])

    def test_automatic_after_a_scale_not_in_the_list_goes_back_to_automatic(self):
        choice.save_setting(2560, 1080, "scale", 1.3)
        window = self.window()
        window.scale_row.set_selected(0)

        self.assertEqual(choice.size_settings(2560, 1080), {})
        self.assertEqual(self.backend.changes, [displays.ModeChange("HDMI-1", "2560x1080@59.98", 1.0)])

        window.refresh()
        self.assertEqual(window.scale_row.model.strings, [label for label, _value in window_module.SCALES])
        self.assertEqual(window.scale_row.selected, 0)
        self.assertEqual(window.scale_row.subtitle, "100% at 2560×1080")

    def test_a_listed_scale_after_one_not_in_the_list_applies(self):
        choice.save_setting(2560, 1080, "scale", 1.3)
        window = self.window()
        window.scale_row.set_selected(3)

        self.assertEqual(choice.size_settings(2560, 1080), {"scale": 1.5})
        self.assertEqual(self.backend.changes[-1].scale, 1.5)

    def test_the_scale_not_in_the_list_applies_again_when_picked(self):
        choice.save_setting(2560, 1080, "scale", 1.3)
        window = self.window()
        window.on_scale(window.scale_row, "pspec")

        self.assertEqual(choice.size_settings(2560, 1080), {"scale": 1.3})
        self.assertEqual(self.backend.changes, [displays.ModeChange("HDMI-1", "2560x1080@59.98", 1.3)])

    def test_a_listed_scale_saved_as_a_whole_number_selects_its_choice(self):
        choice.save_setting(2560, 1080, "scale", 2)
        window = self.window()

        self.assertEqual(window.scale_row.model.strings, [label for label, _value in window_module.SCALES])
        self.assertEqual(window.scale_row.selected, 5)

    def test_an_invalid_saved_scale_shows_automatic(self):
        for value in ("big", -1, 0, True, float("nan"), float("inf"), 10**400):
            with self.subTest(value=value):
                choice.save_setting(2560, 1080, "scale", value)
                window = self.window()

                self.assertEqual(window.scale_row.model.strings, [label for label, _value in window_module.SCALES])
                self.assertEqual(window.scale_row.selected, 0)
                self.assertEqual(window.scale_row.subtitle, "100% at 2560×1080")

    def test_refresh_after_a_switch_shows_the_new_mode_settings(self):
        choice.save_setting(3440, 1440, "scale", 1.5)
        window = self.window()
        self.backend._outputs = {"HDMI-1": [mode("3440x1440@59.24", 3440, 1440, 59.24, current=True)]}
        window.refresh()

        self.assertEqual(window.scale_row.selected, 3)
        self.assertEqual(self.backend.applied, [])


class SupportedScalesTest(WindowTestCase):
    """Mutter supports some scales on each mode, and takes the closest one for any other."""

    def use_scales(self, scales):
        self.backend._outputs = {"HDMI-1": [mode("2360x1640@60.00", 2360, 1640, 60.0, current=True, preferred=True, scales=scales)]}

    def test_the_row_offers_only_the_whole_scales_mutter_supports(self):
        self.use_scales(WHOLE_SCALES)
        window = self.window()

        self.assertEqual(window.scale_row.model.strings, ["Automatic", "100%", "200%"])
        self.assertEqual(window.scale_row.selected, 0)
        # The automatic 150% of a tablet-like mode is not supported: the closest one is
        self.assertEqual(window.scale_row.subtitle, "100% at 2360×1640")

    def test_the_row_offers_only_the_scales_every_monitor_takes_when_mutter_needs_one_scale(self):
        # GNOME on X11: the 1366x768 panel takes only 100%, so 200% would be refused on the virtual monitor
        panel = (("eDP-1", "LGD", "Panel", "0"), [("panel", 1366, 768, 60.0, 1.0, [1.0], {"is-current": True})], {})
        virtual = (("HDMI-1", "VHD", "Virtual", "0"), [("uhd", 3840, 2160, 60.0, 1.0, [1.0, 2.0], {"is-current": True})], {})
        for properties, offered in (({"global-scale-required": True}, ["Automatic", "100%"]), ({}, ["Automatic", "100%", "200%"])):
            with self.subTest(properties=properties):
                self.backend._outputs = displays.mutter_outputs([panel, virtual], properties)
                window = self.window()

                self.assertEqual(window.scale_row.model.strings, offered)

    def test_the_row_offers_the_fractional_scales_mutter_supports(self):
        self.use_scales(FRACTIONAL_SCALES)
        window = self.window()

        self.assertEqual(window.scale_row.model.strings, ["Automatic", "100%", "125%", "150%", "174%", "200%"])
        self.assertEqual(window.scale_row.subtitle, "150% at 2360×1640")

    def test_picking_a_supported_scale_saves_and_applies_it(self):
        self.use_scales(WHOLE_SCALES)
        window = self.window()
        window.scale_row.set_selected(2)

        self.assertEqual(choice.size_settings(2360, 1640), {"scale": 2.0})
        self.assertEqual(self.backend.changes, [displays.ModeChange("HDMI-1", "2360x1640@60.00", 2.0)])

    def test_a_saved_scale_the_mode_does_not_support_shows_as_the_one_mutter_takes(self):
        # Saved by an older version, or in a session with fractional scaling
        choice.save_setting(2360, 1640, "scale", 1.75)
        self.use_scales(WHOLE_SCALES)
        window = self.window()

        self.assertEqual(window.scale_row.model.strings, ["Automatic", "100%", "200%"])
        self.assertEqual(window.scale_row.selected, 2)
        self.assertEqual(window.scale_row.subtitle, "200% at 2360×1640")
        self.assertEqual(self.backend.changes, [])

    def test_a_scale_the_mode_does_not_support_saves_the_one_mutter_takes(self):
        self.use_scales(WHOLE_SCALES)
        window = self.window()
        window.apply_scale(1.75)

        self.assertEqual(choice.size_settings(2360, 1640), {"scale": 2.0})
        self.assertEqual(self.backend.changes, [displays.ModeChange("HDMI-1", "2360x1640@60.00", 2.0)])


class MarkupTest(WindowTestCase):
    """libadwaita reads titles and subtitles as Pango markup by default, where a bare & or < shows blank."""

    def test_a_typed_size_with_markup_characters_shows_in_the_report(self):
        for text in ("1920x1080&", "3440x1440 <"):
            with self.subTest(text=text):
                fake_gi.reset()
                window = self.window()
                window.size_entry.set_text(text)
                window.size_entry.emit("apply")

                self.assertEqual(reports(), [f"Invalid size: Invalid mode: {text} (use WIDTHxHEIGHT[@MHZ][:HZ])"])

    def test_modes_with_markup_characters_show_in_the_timings(self):
        window = self.window()
        window.modes_entry.set_text("1920x1080& <b>")
        window.modes_entry.emit("changed")

        self.assertEqual(window.timings_row.shown_subtitle(), "Invalid: Invalid mode: 1920x1080& (use WIDTHxHEIGHT[@MHZ][:HZ])")

    def test_an_error_message_with_markup_characters_shows_in_the_report(self):
        window = self.window()
        self.backend.error = RuntimeError("GDBus.Error: mode <3440x1440> & rate refused")
        window.mode_rows[0].emit("activated")

        self.assertEqual(reports(), ["Failed: GDBus.Error: mode <3440x1440> & rate refused"])

    def test_names_from_the_system_with_markup_characters_show_in_the_rows(self):
        self.backend._outputs = {"HDMI<1>&": self.backend._outputs["HDMI-1"]}
        self.command_line = "HDMI-A-1&"
        self.output = "DP-1 <free>"
        window = self.window()
        install_row = next(
            widget for widget in widgets_under(window) if widget.constructor_properties.get("title") == "Generate and install EDID"
        )

        self.assertEqual(window.display_row.shown_subtitle(), "X11 (xrandr) · HDMI<1>&")
        self.assertEqual(window.edid_row.shown_subtitle(), "active at boot (HDMI-A-1&)")
        self.assertEqual(install_row.shown_subtitle(), "On DP-1 <free>. Asks for the administrator password.")

    def test_every_row_toast_and_report_shows_its_text_as_it_is(self):
        window = self.window()
        window.toast("a & b")
        window.report("c < d")
        row_types = (fake_gi.Adw.ActionRow, fake_gi.Adw.ComboRow)
        rows = [widget for widget in widgets_under(window) if isinstance(widget, row_types)]

        self.assertEqual(
            sorted(row.constructor_properties["title"] for row in rows),
            ["2560×1080", "3440×1440", "Display", "Generate and install EDID", "Scale", "Timings", "Virtual EDID"],
        )
        self.assertEqual([row.use_markup for row in rows], [False] * len(rows))
        self.assertEqual([toast.use_markup for toast in window.toasts.toasts], [False])
        self.assertEqual(shown_toasts(window), ["a & b"])
        self.assertEqual(reports(), ["c < d"])


class ReportTest(WindowTestCase):
    def test_a_report_is_a_dialog_with_only_ok(self):
        # Its body wraps, where libadwaita 1.5 cuts a toast title to one line
        window = self.window()
        window.report(window_module.NO_AUTHENTICATION_AGENT.format(command="virtual-monitor --size 2880x1800"))
        dialog = fake_gi.AlertDialog.created[-1]

        self.assertEqual(dialog.constructor_properties, {"body": window_module.NO_AUTHENTICATION_AGENT.format(command="virtual-monitor --size 2880x1800")})
        self.assertEqual(dialog.responses, [("close", "OK")])
        self.assertEqual(dialog.presented_on, [window])
        self.assertEqual(toast_titles(window), [])

    def test_the_fake_toast_refuses_a_title_libadwaita_would_cut(self):
        window = self.window()
        window.toast("x" * fake_gi.TOAST_TITLE_CHARACTERS)
        with self.assertRaisesRegex(AssertionError, "^A toast cuts a title of 51 characters: x+$"):
            window.toast("x" * (fake_gi.TOAST_TITLE_CHARACTERS + 1))

        self.assertEqual(toast_titles(window), ["x" * fake_gi.TOAST_TITLE_CHARACTERS])


class VariableRateTest(WindowTestCase):
    """Mutter lists each mode of a monitor with a variable refresh rate (VRR) twice, the copy with +vrr."""

    def setUp(self):
        super().setUp()
        self.backend._outputs["HDMI-1"] = [
            mode("2560x1080@59.98", 2560, 1080, 59.98, current=True),
            mode("2560x1080@59.98+vrr", 2560, 1080, 59.98, variable_rate=True),
        ]

    def test_the_row_of_the_copy_says_its_rate_is_variable(self):
        window = self.window()

        self.assertEqual([row.subtitle for row in window.mode_rows], ["59.98 Hz", "59.98 Hz, variable rate (VRR)"])

    def test_each_row_applies_its_own_mode(self):
        window = self.window()
        window.mode_rows[1].emit("activated")

        self.assertEqual(self.backend.applied, [("HDMI-1", "2560x1080@59.98+vrr")])
        self.assertIsNotNone(window.pending)

    def test_going_back_from_the_copy_takes_the_fixed_mode(self):
        window = self.window()
        window.mode_rows[1].emit("activated")
        window.pending.dialog.emit("response", "revert")

        self.assertEqual(self.backend.applied[-1], ("HDMI-1", "2560x1080@59.98"))

    def test_going_back_to_the_copy_takes_it(self):
        self.backend._outputs["HDMI-1"] = [
            mode("2560x1080@59.98", 2560, 1080, 59.98),
            mode("2560x1080@59.98+vrr", 2560, 1080, 59.98, current=True, variable_rate=True),
            mode("3440x1440@59.24", 3440, 1440, 59.24),
        ]
        window = self.window()
        window.mode_rows[2].emit("activated")
        window.pending.dialog.emit("response", "revert")

        self.assertEqual(self.backend.applied[-1], ("HDMI-1", "2560x1080@59.98+vrr"))


class ModeTest(WindowTestCase):
    def switch(self, window, index=0):
        window.mode_rows[index].emit("activated")
        return fake_gi.AlertDialog.created[-1]

    def test_a_row_compares_with_the_mode_on_screen_now(self):
        # A remote desktop client switched to 3440x1440 after the window listed 2560x1080 as current
        window = self.window()
        self.backend._outputs["HDMI-1"] = [
            mode("3440x1440@59.24", 3440, 1440, 59.24, current=True),
            mode("2560x1080@59.98", 2560, 1080, 59.98),
        ]
        window.mode_rows[0].emit("activated")

        self.assertEqual(questions(), [])
        self.assertEqual(choice.load()[:2], ("HDMI-1", "3440x1440@59.24"))

        self.switch(window, 1).emit("response", "revert")
        self.assertEqual(self.backend.applied[-1], ("HDMI-1", "3440x1440@59.24"))

    def test_a_row_while_the_display_tool_fails_says_so_and_applies_nothing(self):
        window = self.window()
        row = window.mode_rows[0]
        self.backend.outputs = mock.Mock(side_effect=displays.DisplayError("wlr-randr: no reply"))
        row.emit("activated")

        self.assertEqual(reports(), ["Failed: wlr-randr: no reply"])
        self.assertEqual(self.backend.applied, [])
        self.assertEqual(questions(), [])

    def test_a_row_applies_its_mode_under_the_id_listed_now(self):
        # A new EDID set from elsewhere: KScreen lists the row's size under another id
        window = self.window()
        row = window.mode_rows[0]
        self.backend._outputs["HDMI-1"] = [mode("renumbered", 3440, 1440, 59.24), mode("2560x1080@59.98", 2560, 1080, 59.98, current=True)]
        row.emit("activated")

        self.assertEqual(self.backend.applied, [("HDMI-1", "renumbered")])

    def test_a_row_no_longer_listed_says_so_and_lists_the_modes_again(self):
        window = self.window()
        row = window.mode_rows[0]
        self.backend._outputs["HDMI-1"] = [mode("2560x1080@59.98", 2560, 1080, 59.98, current=True)]
        row.emit("activated")

        self.assertEqual(self.backend.applied, [])
        self.assertEqual(reports()[-1], "3440×1440 at 59.24 Hz is no longer listed; pick a mode")
        self.assertEqual(len(window.mode_rows), 1)

    def test_switch_asks_by_size_and_rate_not_by_id(self):
        # KScreen numbers its modes by position: after a new EDID one id may name another size
        window = self.window()
        window.switch_to(mode("1", 2880, 1800, 56.3), mode("1", 2560, 1080, 59.98))
        self.assertIsNotNone(window.pending)

        window.pending = None
        window.switch_to(mode("2", 2560, 1080, 59.98), mode("1", 2560, 1080, 59.98))
        self.assertIsNone(window.pending)

    def test_switch_applies_temporarily_and_asks_to_keep(self):
        window = self.window()
        dialog = self.switch(window)

        self.assertEqual(self.backend.applied, [("HDMI-1", "3440x1440@59.24")])
        self.assertEqual(window.toasts.toasts[-1].constructor_properties["title"], "3440×1440 applied")
        self.assertEqual(dialog.constructor_properties, {"heading": "Keep this resolution?", "body": window_module.countdown_text(15)})
        self.assertEqual(dialog.responses, [("revert", "Go back"), ("keep", "Keep")])
        self.assertEqual(dialog.appearances, {"keep": "suggested"})
        self.assertEqual(dialog.close_response, "revert")
        self.assertEqual(dialog.presented_on, [window])
        self.assertEqual(fake_gi.GLib.second_timeouts, [(1, window.count_down, (window.pending,))])
        self.assertIsNone(choice.load())

    def test_keep_remembers_the_mode(self):
        window = self.window()
        self.switch(window).emit("response", "keep")

        self.assertEqual(choice.load()[:2], ("HDMI-1", "3440x1440@59.24"))
        self.assertIsNone(window.pending)
        self.assertEqual(len(self.backend.applied), 1)

    def test_keep_without_remember_saves_nothing(self):
        window = self.window()
        window.remember.set_active(False)
        self.switch(window).emit("response", "keep")

        self.assertIsNone(choice.load())

    def test_keep_failure_says_so(self):
        window = self.window()
        dialog = self.switch(window)
        with mock.patch.object(choice, "save", side_effect=PermissionError("mode.json")):
            dialog.emit("response", "keep")

        self.assertEqual(reports()[-1], "Failed: mode.json")

    def test_keep_notes_the_virtual_monitors_output(self):
        window = self.window()
        self.switch(window).emit("response", "keep")

        self.assertEqual(choice.load(), ("HDMI-1", "3440x1440@59.24", (3440, 1440, 59.24, False), True))

    def test_keep_while_the_display_tool_fails_says_so(self):
        window = self.window()
        dialog = self.switch(window)
        with mock.patch.object(self.backend, "outputs", side_effect=displays.DisplayError("xrandr --query: gone")):
            dialog.emit("response", "keep")

        self.assertEqual(reports()[-1], "Failed: xrandr --query: gone")
        self.assertIsNone(choice.load())

    def test_keep_with_an_unreadable_edid_finds_the_virtual_monitor_by_name(self):
        window = self.window()
        dialog = self.switch(window)
        with mock.patch.object(self.backend, "edid_connectors", side_effect=displays.DisplayError("xrandr --verbose: gone")):
            dialog.emit("response", "keep")

        self.assertEqual(toast_titles(window)[-1], "3440×1440 applied")
        self.assertEqual(choice.load(), ("HDMI-1", "3440x1440@59.24", (3440, 1440, 59.24, False), True))

    def test_a_new_dialog_closes_the_one_still_waiting(self):
        window = self.window()
        first = self.switch(window)
        first_pending = window.pending
        window.ask_to_keep(mode("1920x1080@60.00", 1920, 1080, 60.0), first_pending.previous)
        second = fake_gi.AlertDialog.created[-1]

        self.assertIsNot(second, first)
        self.assertTrue(first.force_closed)
        self.assertFalse(second.force_closed)
        self.assertEqual(window.pending.dialog, second)

        first.emit("response", "revert")
        self.assertEqual(len(self.backend.applied), 1)
        self.assertIs(window.pending.dialog, second)

    def test_a_new_switch_while_one_waits_keeps_the_new_mode(self):
        """The Go back that libadwaita sends as it closes the old dialog must not undo the new switch."""
        window = self.window()
        first = self.switch(window)
        self.backend._outputs["HDMI-1"] = [
            mode("3440x1440@59.24", 3440, 1440, 59.24, current=True, preferred=True),
            mode("2560x1080@59.98", 2560, 1080, 59.98),
            mode("1920x1080@60.00", 1920, 1080, 60.0),
        ]
        window.refresh()
        second = self.switch(window, 2)

        self.assertTrue(first.force_closed)
        self.assertEqual(self.backend.applied, [("HDMI-1", "3440x1440@59.24"), ("HDMI-1", "1920x1080@60.00")])
        self.assertIs(window.pending.dialog, second)
        self.assertEqual((window.pending.mode.id, window.pending.previous.id), ("1920x1080@60.00", "3440x1440@59.24"))

    def test_closing_without_a_dialog_does_nothing(self):
        window = self.window()
        window.close_pending()

        self.assertIsNone(window.pending)
        self.assertEqual(questions(), [])

    def test_go_back_restores_the_previous_mode(self):
        window = self.window()
        self.switch(window).emit("response", "revert")

        self.assertEqual(self.backend.applied[-1], ("HDMI-1", "2560x1080@59.98"))
        self.assertEqual(window.toasts.toasts[-1].constructor_properties["title"], "Went back to 2560×1080 at 59.98 Hz")
        self.assertIsNone(choice.load())

    def test_closing_the_window_while_a_switch_waits_goes_back_and_stays(self):
        # Alt+F4 with no picture: libadwaita closes the question, with Go back, and the window stays
        window = self.window()
        dialog = self.switch(window)

        self.assertIs(window.emit("close-request"), True)
        self.assertTrue(dialog.closed)
        self.assertIsNone(window.pending)
        self.assertEqual(self.backend.applied[-1], ("HDMI-1", "2560x1080@59.98"))
        self.assertEqual(toast_titles(window)[-1], "Went back to 2560×1080 at 59.98 Hz")
        self.assertIsNone(choice.load())

        self.assertIs(window.emit("close-request"), False)
        self.assertEqual(len(self.backend.applied), 2)

    def test_closing_the_window_with_no_switch_waiting_applies_nothing(self):
        window = self.window()

        self.assertIs(window.emit("close-request"), False)
        self.assertEqual(self.backend.applied, [])
        self.assertEqual(messages(window), [])

    def test_go_back_after_a_new_edid_takes_the_closest_rate_of_the_previous_size(self):
        # Other size keeps the default sizes at their own rates: 2560x1080 may now be listed at 50 Hz only
        window = self.window()
        dialog = self.switch(window)
        self.backend._outputs["HDMI-1"] = [
            mode("3440x1440@59.24", 3440, 1440, 59.24, preferred=True),
            mode("2560x1080@30.00", 2560, 1080, 30.0),
            mode("2560x1080@50.00", 2560, 1080, 50.0),
            mode("2560x1080@75.00", 2560, 1080, 75.0),
        ]
        dialog.emit("response", "revert")

        self.assertEqual(self.backend.applied[-1], ("HDMI-1", "2560x1080@50.00"))
        self.assertEqual(toast_titles(window)[-1], "Went back to 2560×1080 at 50.00 Hz")

    def test_go_back_to_a_size_no_longer_listed_takes_the_default_of_the_edid(self):
        window = self.window()
        dialog = self.switch(window)
        self.backend._outputs["HDMI-1"] = [
            mode("1920x1080@60.00", 1920, 1080, 60.0),
            mode("3440x1440@59.24", 3440, 1440, 59.24, current=True),
            mode("1280x720@60.00", 1280, 720, 60.0, preferred=True),
        ]
        dialog.emit("response", "revert")

        self.assertEqual(self.backend.applied[-1], ("HDMI-1", "1280x720@60.00"))
        self.assertEqual(toast_titles(window)[-1], "Went back to 1280×720 at 60.00 Hz")

    def test_go_back_never_applies_the_mode_it_reverts(self):
        # A new EDID from Other size has the new size as its default, and maybe the previous size at
        # another rate only: going back takes another listed mode, the first one
        window = self.window()
        dialog = self.switch(window)
        self.backend._outputs["HDMI-1"] = [
            mode("1920x1080@60.00", 1920, 1080, 60.0),
            mode("3440x1440@59.24", 3440, 1440, 59.24, current=True, preferred=True),
            mode("1280x720@60.00", 1280, 720, 60.0),
        ]
        dialog.emit("response", "revert")

        self.assertEqual(self.backend.applied[-1], ("HDMI-1", "1920x1080@60.00"))
        self.assertEqual(toast_titles(window)[-1], "Went back to 1920×1080 at 60.00 Hz")

    def test_go_back_with_neither_the_size_nor_a_default_says_so(self):
        window = self.window()
        dialog = self.switch(window)
        self.backend._outputs["HDMI-1"] = [mode("3440x1440@59.24", 3440, 1440, 59.24, current=True)]
        dialog.emit("response", "revert")

        self.assertEqual(self.backend.applied, [("HDMI-1", "3440x1440@59.24")])
        self.assertEqual(reports()[-1], "2560×1080 is no longer listed; pick a mode")

    def test_go_back_finds_the_previous_mode_under_a_new_id(self):
        # KScreen numbers its modes by position: after a new EDID the previous size has another id
        window = self.window()
        dialog = self.switch(window)
        self.backend._outputs["HDMI-1"] = [
            mode("2560x1080@59.98", 3440, 1440, 59.24),
            mode("renumbered", 2560, 1080, 59.98),
        ]
        dialog.emit("response", "revert")

        self.assertEqual(self.backend.applied[-1], ("HDMI-1", "renumbered"))
        self.assertEqual(toast_titles(window)[-1], "Went back to 2560×1080 at 59.98 Hz")

    def test_go_back_when_the_display_tool_fails_says_so(self):
        window = self.window()
        dialog = self.switch(window)
        self.backend.outputs = mock.Mock(side_effect=displays.DisplayError("kscreen-doctor did not answer in 10 seconds"))
        dialog.emit("response", "revert")

        self.assertEqual(self.backend.applied, [("HDMI-1", "3440x1440@59.24")])
        self.assertEqual(reports()[-1], "Failed: kscreen-doctor did not answer in 10 seconds")

    def test_failed_go_back_says_so(self):
        window = self.window()
        dialog = self.switch(window)
        self.backend.error = RuntimeError("no output")
        dialog.emit("response", "revert")

        self.assertEqual(reports()[-1], "Failed: no output")

    def test_countdown_goes_back_when_nobody_answers(self):
        window = self.window()
        dialog = self.switch(window)
        (_seconds, count_down, (pending,)), = fake_gi.GLib.second_timeouts

        for remaining in range(14, 0, -1):
            self.assertIs(count_down(pending), fake_gi.GLib.SOURCE_CONTINUE)
            self.assertEqual(dialog.body, window_module.countdown_text(remaining))

        self.assertEqual(len(self.backend.applied), 1)

        self.assertIs(count_down(pending), fake_gi.GLib.SOURCE_REMOVE)
        self.assertTrue(dialog.force_closed)
        self.assertIsNone(window.pending)
        # Once: the Go back that libadwaita sends as it closes the dialog is not a second one
        self.assertEqual(self.backend.applied, [("HDMI-1", "3440x1440@59.24"), ("HDMI-1", "2560x1080@59.98")])

    def test_answer_after_the_countdown_is_ignored(self):
        window = self.window()
        dialog = self.switch(window)
        window.pending.remaining = 1
        window.count_down(window.pending)
        dialog.emit("response", "keep")

        self.assertEqual(len(self.backend.applied), 2)
        self.assertIsNone(choice.load())

    def test_countdown_stops_after_an_answer(self):
        window = self.window()
        dialog = self.switch(window)
        (_seconds, count_down, (pending,)), = fake_gi.GLib.second_timeouts
        dialog.emit("response", "keep")

        self.assertIs(count_down(pending), fake_gi.GLib.SOURCE_REMOVE)
        self.assertEqual(pending.remaining, 15)

    def test_old_countdown_does_not_touch_a_newer_switch(self):
        window = self.window()
        first = self.switch(window)
        first.emit("response", "keep")
        self.switch(window)
        (_seconds, old_count_down, (old_pending,)) = fake_gi.GLib.second_timeouts[0]

        self.assertIs(old_count_down(old_pending), fake_gi.GLib.SOURCE_REMOVE)
        self.assertEqual(window.pending.remaining, 15)

    def test_current_mode_applies_without_asking(self):
        window = self.window()
        window.mode_rows[1].emit("activated")

        self.assertEqual(questions(), [])
        self.assertEqual(self.backend.applied, [("HDMI-1", "2560x1080@59.98")])
        self.assertEqual(choice.load()[:2], ("HDMI-1", "2560x1080@59.98"))

    def test_without_current_mode_applies_without_asking(self):
        self.backend._outputs = {"HDMI-1": [mode("1920x1080@60.00", 1920, 1080, 60.0)]}
        window = self.window()
        window.remember.set_active(False)
        window.mode_rows[0].emit("activated")

        self.assertEqual(questions(), [])
        self.assertIsNone(choice.load())

    def test_refreshes_once_after_applying(self):
        window = self.window()
        window.mode_rows[0].emit("activated")
        (delay, callback), = fake_gi.GLib.timeouts

        self.assertEqual(delay, 600)
        self.backend._outputs = {"HDMI-1": []}
        self.assertIs(callback(), fake_gi.GLib.SOURCE_REMOVE)
        self.assertEqual(window.mode_rows, [])

    def test_failure_says_so_and_does_not_refresh(self):
        window = self.window()
        self.backend.error = RuntimeError("xrandr: Configure crtc 0 failed")
        window.mode_rows[0].emit("activated")

        self.assertEqual(reports()[-1], "Failed: xrandr: Configure crtc 0 failed")
        self.assertEqual(fake_gi.GLib.timeouts, [])
        self.assertEqual(questions(), [])
        self.assertIsNone(choice.load())


class SizeTest(WindowTestCase):
    def type_size(self, window, text):
        window.size_entry.set_text(text)
        window.size_entry.emit("apply")

    def new_size(self, text="2880x1800"):
        """Types a size the output does not list and lets set-edid.sh succeed; returns the window and the wait."""
        window = self.window()
        self.type_size(window, text)
        fake_gi.Subprocess.created[-1].finish(0)
        (milliseconds, wait), = fake_gi.GLib.timeouts
        self.assertEqual(milliseconds, 500)
        fake_gi.GLib.timeouts.clear()
        return window, wait

    def list_new_mode(self):
        self.backend._outputs["HDMI-1"].append(mode("2880x1800@56.30", 2880, 1800, 56.3))

    def test_size_group(self):
        window = self.window()
        view = window.navigation.children[0].constructor_properties["child"]
        group = view.content.children[-1]

        self.assertEqual(group.constructor_properties, {"title": "Other size", "description": window_module.SIZE_HELP})
        self.assertEqual(group.children, [window.size_entry])
        self.assertEqual(window.size_entry.constructor_properties, {"title": "Size, like 2880x1800", "show_apply_button": True})
        self.assertTrue(window.size_entry.sensitive)

    def test_size_needs_a_monitor(self):
        self.backend = Backend({})
        window = self.window()

        self.assertFalse(window.size_entry.sensitive)

    def test_listed_size_switches_and_asks_to_keep(self):
        window = self.window()
        self.type_size(window, " 3440x1440 ")

        self.assertEqual(self.backend.applied, [("HDMI-1", "3440x1440@59.24")])
        self.assertEqual(window.pending.previous.id, "2560x1080@59.98")
        self.assertEqual(fake_gi.Subprocess.created, [])

    def test_listed_size_goes_back_to_the_mode_another_app_switched_to(self):
        window = self.window()
        self.switched_by_another_app()
        self.type_size(window, "2560x1080")

        self.assertEqual(window.pending.previous.id, "1920x1080@60.00")

    def test_new_size_goes_back_to_the_mode_another_app_switched_to(self):
        window = self.window()
        self.switched_by_another_app()
        self.type_size(window, "2880x1800")
        fake_gi.Subprocess.created[-1].finish(0)
        (_milliseconds, wait), = fake_gi.GLib.timeouts
        self.list_new_mode()
        wait()

        self.assertEqual(window.pending.previous.id, "1920x1080@60.00")

    def switched_by_another_app(self):
        """A remote desktop client switches to 1920x1080 after the window listed the modes."""
        self.backend._outputs["HDMI-1"] = [
            mode("3440x1440@59.24", 3440, 1440, 59.24, preferred=True),
            mode("2560x1080@59.98", 2560, 1080, 59.98),
            mode("1920x1080@60.00", 1920, 1080, 60.0, current=True),
        ]

    def test_current_size_applies_without_asking(self):
        window = self.window()
        self.type_size(window, "2560x1080")

        self.assertEqual(self.backend.applied, [("HDMI-1", "2560x1080@59.98")])
        self.assertIsNone(window.pending)
        self.assertEqual(choice.load()[:2], ("HDMI-1", "2560x1080@59.98"))

    def test_invalid_size_says_so(self):
        window = self.window()
        self.type_size(window, "2880")

        self.assertEqual(reports()[-1], "Invalid size: Invalid mode: 2880 (use WIDTHxHEIGHT[@MHZ][:HZ])")
        self.assertEqual(fake_gi.Subprocess.created, [])
        self.assertEqual(self.backend.applied, [])

    def test_new_size_needs_the_virtual_monitor(self):
        self.command_line = None
        window = self.window()
        self.type_size(window, "2880x1800")

        self.assertEqual(reports()[-1], edid_setup.NOT_INSTALLED)
        self.assertEqual(fake_gi.Subprocess.created, [])
        self.assertTrue(window.size_entry.sensitive)

    def virtual_machine(self):
        """A virtual machine whose display tool adds no mode, without the virtual monitor at this boot."""
        self.command_line = None
        self.virtual_output = "Virtual-1"
        self.backend = Backend({"Virtual-1": [mode("1280x800@74.99", 1280, 800, 74.99, current=True)]})

    def test_new_size_in_a_virtual_machine_comes_at_boot(self):
        """Restart is offered with systemctl, which the CI containers lack."""
        self.virtual_machine()
        patcher = mock.patch.object(window_module.shutil, "which", return_value="/usr/bin/systemctl")
        patcher.start()
        self.addCleanup(patcher.stop)
        window = self.window()
        self.type_size(window, "2560x1440")

        (process,) = fake_gi.Subprocess.created
        timing = edid.parse_mode("2560x1440")
        self.assertEqual(process.command[:3], ["pkexec", "bash", str(edid_setup.INSTALL_SCRIPT)])
        self.assertEqual(process.command[-2:], ["Virtual-1", edid_setup.boot_mode(timing)])
        self.assertEqual(Path(process.command[-3]).read_bytes(), edid.generate(["2560x1440", *edid.DEFAULT_MODES])[1])
        self.assertFalse(window.size_entry.sensitive)

        process.finish(status=0, output="Done\n")
        (dialog,) = questions()
        self.assertEqual(dialog.constructor_properties, {"heading": "EDID installed", "body": "Restart for it to take effect. Restart now?"})
        self.assertEqual(self.backend.applied, [])
        self.assertTrue(window.size_entry.sensitive)

    def test_new_size_in_a_virtual_machine_that_fails_names_the_command(self):
        self.virtual_machine()
        window = self.window()
        self.type_size(window, "2560x1440")
        fake_gi.Subprocess.created[0].finish(status=127, output=PKEXEC_NO_AGENT)

        self.assertEqual(reports(), [window_module.NO_AUTHENTICATION_AGENT.format(command="virtual-monitor --size 2560x1440")])
        self.assertEqual(questions(), [])

    def test_new_size_in_a_virtual_machine_whose_edid_cannot_be_written(self):
        self.virtual_machine()
        window = self.window()
        with mock.patch("pathlib.Path.write_bytes", side_effect=OSError(30, "Read-only file system")):
            self.type_size(window, "2560x1440")

        self.assertEqual(reports(), ["Cannot write the EDID file, so nothing changed: [Errno 30] Read-only file system"])
        self.assertEqual(fake_gi.Subprocess.created, [])
        self.assertTrue(window.size_entry.sensitive)

    def test_new_size_in_a_virtual_machine_with_the_virtual_monitor_is_added_through_xrandr(self):
        """Its driver takes no new EDID while it runs, even with the virtual monitor installed at boot."""
        self.adding_backend()
        self.command_line = "HDMI-A-1"
        self.virtual_output = "Virtual-1"
        window = self.window()
        self.type_size(window, "3440x1200")

        self.assertEqual(self.backend.applied, [("HDMI-1", "3440x1200@59.97")])
        self.assertEqual(fake_gi.Subprocess.created, [])

    def adding_backend(self, lists_added=True, error=None):
        """The backend as xrandr: it adds modes, listing one of the timing's size unless lists_added is
        False, or failing with error."""
        backend = self.backend
        backend.adds_modes = True

        def add_mode(connector, timing):
            if error:
                raise error

            if lists_added:
                backend._outputs[connector].append(mode("3440x1200@59.97", timing.width, timing.height, round(timing.refresh, 2)))

        backend.add_mode = add_mode
        self.command_line = None

    def test_new_size_without_the_virtual_monitor_is_added_through_xrandr(self):
        self.adding_backend()
        window = self.window()
        self.type_size(window, "3440x1200")

        self.assertEqual(self.backend.applied, [("HDMI-1", "3440x1200@59.97")])
        self.assertEqual(window.pending.previous.id, "2560x1080@59.98")
        self.assertEqual(fake_gi.Subprocess.created, [])

    def test_new_size_with_the_virtual_monitor_gets_an_edid_also_through_xrandr(self):
        # The EDID stays at every boot, while a mode xrandr adds lasts until the X server ends
        self.adding_backend()
        self.command_line = "HDMI-A-1"
        window = self.window()
        self.type_size(window, "2880x1800")

        self.assertEqual(len(fake_gi.Subprocess.created), 1)
        self.assertEqual(self.backend.applied, [])

    def test_new_size_xrandr_does_not_list_says_so(self):
        self.adding_backend(lists_added=False)
        window = self.window()
        self.type_size(window, "3440x1200")

        self.assertEqual(reports()[-1], "The desktop does not list 3440×1200")
        self.assertEqual(self.backend.applied, [])
        self.assertEqual(fake_gi.Subprocess.created, [])

    def test_new_size_xrandr_refuses_says_so(self):
        self.adding_backend(error=displays.DisplayError("xrandr --addmode: BadMatch"))
        window = self.window()
        self.type_size(window, "3440x1200")

        self.assertEqual(reports()[-1], "Failed: xrandr --addmode: BadMatch")
        self.assertEqual(self.backend.applied, [])

    def test_new_size_needs_the_virtual_monitors_output(self):
        """wlr-randr, KScreen and cosmic-randr leave out the virtual monitor's output while it is off: the
        new EDID would go to it while the window waited on the panel, the only output listed."""
        self.backend = Backend({"eDP-1": [mode("1920x1080@60.00", 1920, 1080, 60.0, current=True, preferred=True)]})
        window = self.window()
        with mock.patch.object(edid_setup, "write_edid") as write_edid:
            self.type_size(window, "2880x1800")

        self.assertEqual(reports(), [edid_setup.NOT_VIRTUAL_OUTPUT.format(connector="eDP-1", size="2880×1800")])
        write_edid.assert_not_called()
        self.assertEqual(fake_gi.Subprocess.created, [])
        self.assertEqual(fake_gi.GLib.timeouts, [])
        self.assertIsNone(window.waiting_size)
        self.assertTrue(window.size_entry.sensitive)
        self.assertEqual(self.backend.applied, [])

    def test_new_size_stops_when_the_outputs_cannot_be_read(self):
        window = self.window()
        with mock.patch.object(displays, "virtual_connectors", side_effect=RuntimeError("Mutter's DBus went away")):
            self.type_size(window, "2880x1800")

        self.assertEqual(reports(), ["Failed: Mutter's DBus went away"])
        self.assertEqual(fake_gi.Subprocess.created, [])
        self.assertTrue(window.size_entry.sensitive)

    def test_new_size_runs_set_edid_with_pkexec(self):
        window = self.window()
        self.type_size(window, "  2880x1800 ")
        (process,) = fake_gi.Subprocess.created
        written = Path(process.command[-2])

        self.assertEqual(process.command[:3], ["pkexec", "bash", str(edid_setup.SET_SCRIPT)])
        self.assertEqual(process.command[-1], "HDMI-A-1")
        self.assertEqual(written.read_bytes(), edid.generate(["2880x1800", *edid.DEFAULT_MODES])[1])
        self.assertFalse(window.size_entry.sensitive)
        self.assertEqual(fake_gi.GLib.timeouts, [])

    def test_cancelled_password_prompt_says_so(self):
        window = self.window()
        self.type_size(window, "2880x1800")
        fake_gi.Subprocess.created[-1].finish(126, PKEXEC_DISMISSED)

        self.assertTrue(window.size_entry.sensitive)
        self.assertEqual(reports()[-1], "Cancelled: the EDID did not change")
        self.assertEqual(fake_gi.GLib.timeouts, [])

    def test_refused_authorization_says_so(self):
        window = self.window()
        self.type_size(window, "2880x1800")
        fake_gi.Subprocess.created[-1].finish(127, PKEXEC_NOT_AUTHORIZED)

        self.assertTrue(window.size_entry.sensitive)
        self.assertEqual(reports()[-1], "Not authorized: the EDID did not change")
        self.assertEqual(fake_gi.GLib.timeouts, [])

    def test_without_an_authentication_agent_points_to_the_terminal(self):
        for output in (PKEXEC_NO_AGENT, PKEXEC_NO_TEXTUAL_AGENT):
            with self.subTest(output=output):
                window = self.window()
                self.type_size(window, " 2880x1800@300 ")
                fake_gi.Subprocess.created[-1].finish(127, output)

                self.assertEqual(
                    reports()[-1],
                    window_module.NO_AUTHENTICATION_AGENT.format(command="virtual-monitor --size 2880x1800@300"),
                )
                self.assertTrue(window.size_entry.sensitive)
                self.assertEqual(fake_gi.GLib.timeouts, [])

    def test_the_edid_file_goes_once_set_edid_ends(self):
        for status in (0, 1):
            with self.subTest(status=status):
                window = self.window()
                self.type_size(window, "2880x1800")
                written = Path(fake_gi.Subprocess.created[-1].command[-2])
                self.assertTrue(written.is_file())

                fake_gi.Subprocess.created[-1].finish(status)
                self.assertFalse(written.parent.exists())
                self.assertEqual(edid_setup.EDID_FOLDERS, [])

    def test_install_stays_off_while_set_edid_runs(self):
        window = self.window()
        self.type_size(window, "2880x1800")
        window.modes_entry.set_text("1920x1080@148.5")
        window.modes_entry.emit("changed")

        self.assertFalse(window.install_button.sensitive)
        self.assertEqual(window.timings_row.subtitle, "1920x1080 @ 148.5 MHz = 60.00 Hz")
        fake_gi.Subprocess.created[-1].finish(0)
        self.assertTrue(window.install_button.sensitive)

    def test_a_switch_while_set_edid_runs_keeps_the_entry_off(self):
        window = self.window()
        self.type_size(window, "2880x1800")
        window.mode_rows[0].emit("activated")
        (milliseconds, refresh), = fake_gi.GLib.timeouts
        self.assertEqual(milliseconds, window_module.REFRESH_DELAY_MILLISECONDS)
        refresh()

        self.assertFalse(window.size_entry.sensitive)
        fake_gi.Subprocess.created[-1].finish(0)
        self.assertTrue(window.size_entry.sensitive)

    def test_a_scale_change_while_set_edid_runs_keeps_the_entry_off(self):
        window = self.window()
        self.type_size(window, "2880x1800")
        window.scale_row.set_selected(3)
        (milliseconds, refresh), = fake_gi.GLib.timeouts
        self.assertEqual(milliseconds, window_module.REFRESH_DELAY_MILLISECONDS)
        refresh()

        self.assertEqual(self.backend.changes[-1].scale, 1.5)
        self.assertFalse(window.size_entry.sensitive)
        fake_gi.Subprocess.created[-1].finish(1, "Failed to set the EDID\n")
        self.assertTrue(window.size_entry.sensitive)

    def test_a_silent_failure_shows_the_exit_status(self):
        window = self.window()
        self.type_size(window, "2880x1800")
        fake_gi.Subprocess.created[-1].finish(1, " \n")

        self.assertEqual(reports()[-1], "Failed with exit status 1: the EDID did not change")

    def test_failed_set_edid_shows_why(self):
        window = self.window()
        self.type_size(window, "2880x1800")
        fake_gi.Subprocess.created[-1].finish(1, "==> checking\nNo EDID override for HDMI-A-1: install the modes\n\n")

        self.assertTrue(window.size_entry.sensitive)
        self.assertEqual(reports()[-1], "Failed: No EDID override for HDMI-A-1: install the modes")
        self.assertEqual(fake_gi.GLib.timeouts, [])

    def test_size_while_the_display_tool_fails_says_so(self):
        window = self.window()
        with mock.patch.object(self.backend, "outputs", side_effect=RuntimeError("cosmic-randr list: gone")):
            self.type_size(window, "3440x1440")

        self.assertEqual(reports()[-1], "Failed: cosmic-randr list: gone")
        self.assertEqual(fake_gi.Subprocess.created, [])
        self.assertEqual(self.backend.applied, [])

    def test_new_size_switches_once_listed_and_asks_to_keep(self):
        window, wait = self.new_size()
        self.assertTrue(window.size_entry.sensitive)

        self.assertIs(wait(), fake_gi.GLib.SOURCE_CONTINUE)
        self.assertEqual(self.backend.applied, [])

        self.list_new_mode()
        self.assertIs(wait(), fake_gi.GLib.SOURCE_REMOVE)
        self.assertEqual(self.backend.applied, [("HDMI-1", "2880x1800@56.30")])
        self.assertEqual((window.pending.mode.id, window.pending.previous.id), ("2880x1800@56.30", "2560x1080@59.98"))

    def test_new_size_gives_up_after_the_last_check(self):
        window, wait = self.new_size()
        answers = [wait() for _attempt in range(edid_setup.WAIT_ATTEMPTS)]

        self.assertEqual(answers, [fake_gi.GLib.SOURCE_CONTINUE] * (edid_setup.WAIT_ATTEMPTS - 1) + [fake_gi.GLib.SOURCE_REMOVE])
        self.assertEqual(reports()[-1], "The desktop does not list 2880×1800")
        self.assertEqual(self.backend.applied, [])

    def test_giving_up_shows_the_modes_again(self):
        window, wait = self.new_size()
        rows = window.mode_rows
        for _attempt in range(edid_setup.WAIT_ATTEMPTS):
            wait()

        self.assertIsNot(window.mode_rows, rows)

    def test_a_mode_picked_while_waiting_stops_the_wait(self):
        window, wait = self.new_size()
        window.mode_rows[0].emit("activated")
        picked = window.pending
        self.list_new_mode()

        self.assertIs(wait(), fake_gi.GLib.SOURCE_REMOVE)
        self.assertEqual(self.backend.applied, [("HDMI-1", "3440x1440@59.24")])
        self.assertIs(window.pending, picked)
        self.assertEqual(questions(), [picked.dialog])
        self.assertFalse(picked.dialog.force_closed)

    def test_a_mode_picked_while_set_edid_runs_stops_the_wait(self):
        window = self.window()
        self.type_size(window, "2880x1800")
        window.mode_rows[0].emit("activated")
        fake_gi.Subprocess.created[-1].finish(0)
        (_milliseconds, wait), = fake_gi.GLib.timeouts[-1:]
        self.list_new_mode()

        self.assertIs(wait(), fake_gi.GLib.SOURCE_REMOVE)
        self.assertEqual(self.backend.applied, [("HDMI-1", "3440x1440@59.24")])

    def test_a_listed_size_typed_while_waiting_stops_the_wait(self):
        window, wait = self.new_size()
        self.type_size(window, "3440x1440")
        self.list_new_mode()

        self.assertIs(wait(), fake_gi.GLib.SOURCE_REMOVE)
        self.assertEqual(self.backend.applied, [("HDMI-1", "3440x1440@59.24")])

    def test_a_new_size_typed_while_waiting_replaces_the_wait(self):
        window, first_wait = self.new_size()
        self.type_size(window, "2880x1800@300")
        fake_gi.Subprocess.created[-1].finish(0)
        (_milliseconds, second_wait), = fake_gi.GLib.timeouts
        self.backend._outputs["HDMI-1"].append(mode("2880x1800@54.13", 2880, 1800, 54.13))

        self.assertIs(first_wait(), fake_gi.GLib.SOURCE_REMOVE)
        self.assertEqual(self.backend.applied, [])
        self.assertIs(second_wait(), fake_gi.GLib.SOURCE_REMOVE)
        self.assertEqual(self.backend.applied, [("HDMI-1", "2880x1800@54.13")])

    def test_a_new_size_waits_past_the_mode_of_that_size_listed_before(self):
        """2560x1080:50 on an output that lists 2560x1080 at 59.98 Hz: until the desktop reads the new EDID
        it still lists the old mode, which Mutter or xrandr would refuse, and whose KScreen id may name another."""
        window, wait = self.new_size("2560x1080:50")

        self.assertIs(wait(), fake_gi.GLib.SOURCE_CONTINUE)
        self.assertEqual(self.backend.applied, [])

        self.backend._outputs["HDMI-1"] = [mode("2560x1080@49.99", 2560, 1080, 49.99), mode("3440x1440@59.24", 3440, 1440, 59.24, preferred=True)]
        self.assertIs(wait(), fake_gi.GLib.SOURCE_REMOVE)
        self.assertEqual(self.backend.applied, [("HDMI-1", "2560x1080@49.99")])
        self.assertEqual((window.pending.mode.id, window.pending.previous.id), ("2560x1080@49.99", "2560x1080@59.98"))

    def test_a_new_edid_with_the_same_modes_switches_at_the_last_check(self):
        """2560x1080:60 gives the mode the output already lists: the listing stays as it was."""
        window, wait = self.new_size("2560x1080:60")
        answers = [wait() for _attempt in range(edid_setup.WAIT_ATTEMPTS - 1)]

        self.assertEqual(answers, [fake_gi.GLib.SOURCE_CONTINUE] * (edid_setup.WAIT_ATTEMPTS - 1))
        self.assertEqual(self.backend.applied, [])
        self.assertIs(wait(), fake_gi.GLib.SOURCE_REMOVE)
        self.assertEqual(self.backend.applied, [("HDMI-1", "2560x1080@59.98")])
        self.assertIsNone(window.pending)

    def test_a_new_size_gives_up_when_only_the_old_rate_is_listed(self):
        window, wait = self.new_size("2560x1080:50")
        answers = [wait() for _attempt in range(edid_setup.WAIT_ATTEMPTS)]

        self.assertEqual(answers, [fake_gi.GLib.SOURCE_CONTINUE] * (edid_setup.WAIT_ATTEMPTS - 1) + [fake_gi.GLib.SOURCE_REMOVE])
        self.assertEqual(reports()[-1], "The desktop does not list 2560×1080")
        self.assertEqual(self.backend.applied, [])

    def test_wait_ends_saying_so_when_dbus_fails(self):
        # Mutter raises GLib.Error, not DisplayError, while gnome-shell restarts
        window, wait = self.new_size()
        with mock.patch.object(self.backend, "outputs", side_effect=RuntimeError("GDBus.Error: no reply")):
            self.assertIs(wait(), fake_gi.GLib.SOURCE_REMOVE)

        self.assertEqual(reports()[-1], "Failed: GDBus.Error: no reply")
        self.list_new_mode()
        self.assertEqual(self.backend.applied, [])

    def test_new_size_whose_edid_cannot_be_written_says_so(self):
        window = self.window()
        with mock.patch("tempfile.mkdtemp", side_effect=OSError(28, "No space left on device")):
            self.type_size(window, "2880x1800")

        self.assertEqual(reports()[-1], "Cannot write the EDID file, so nothing changed: [Errno 28] No space left on device")
        self.assertEqual(fake_gi.Subprocess.created, [])
        self.assertIsNone(window.waiting_size)
        self.assertTrue(window.size_entry.sensitive)

    def test_wait_survives_the_output_going_away(self):
        window, wait = self.new_size()
        # While the output is off, the display tool fails
        with mock.patch.object(self.backend, "outputs", side_effect=displays.DisplayError("gone")):
            self.assertIs(wait(), fake_gi.GLib.SOURCE_CONTINUE)

        self.list_new_mode()
        self.assertIs(wait(), fake_gi.GLib.SOURCE_REMOVE)


class HelpersTest(unittest.TestCase):
    def test_failure_text(self):
        self.assertEqual(window_module.failure_text(127, PKEXEC_NOT_AUTHORIZED, "x"), "Not authorized: the EDID did not change")
        self.assertEqual(window_module.failure_text(126, PKEXEC_DISMISSED, "x"), "Cancelled: the EDID did not change")
        self.assertEqual(window_module.failure_text(1, "No authentication agent found.\n", "x"), "Failed: No authentication agent found.")
        self.assertEqual(
            window_module.failure_text(127, PKEXEC_NO_AGENT, "virtual-monitor --size 2880x1800"),
            "No polkit authentication agent is running to ask for the administrator password, so the EDID did not "
            "change. Run this in a terminal instead: virtual-monitor --size 2880x1800",
        )

    def test_install_terminal_command(self):
        self.assertEqual(
            window_module.install_terminal_command(["2360x1640", "1920x1200@200"]),
            "virtual-monitor --install-edid --modes '2360x1640 1920x1200@200'",
        )

    def test_choice_index(self):
        self.assertEqual(window_module.choice_index(window_module.SCALES, 1.5), 3)
        self.assertEqual(window_module.choice_index(window_module.SCALES, 1.1), 0)

    def test_scale_choices_add_a_scale_not_in_the_list(self):
        any_scale = mode("a", 1920, 1080, 60.0)
        self.assertIs(window_module.scale_choices(any_scale, None), window_module.SCALES)
        self.assertIs(window_module.scale_choices(any_scale, 1.25), window_module.SCALES)
        self.assertEqual(window_module.scale_choices(any_scale, 1.3), (*window_module.SCALES, ("130%", 1.3)))
        self.assertEqual(window_module.scale_choices(any_scale, 2.4), (*window_module.SCALES, ("240%", 2.4)))

    def test_scale_choices_offer_the_scales_the_mode_supports(self):
        whole = mode("a", 2360, 1640, 60.0, scales=WHOLE_SCALES)
        offered = (("Automatic", None), ("100%", 1.0), ("200%", 2.0))
        self.assertEqual(window_module.scale_choices(whole, None), offered)
        self.assertEqual(window_module.scale_choices(whole, 2.0), offered)
        self.assertEqual(window_module.scale_choices(whole, 3.0), (*offered, ("300%", 3.0)))

    def test_percent_text(self):
        self.assertEqual(window_module.percent_text(1.25), "125%")
        self.assertEqual(window_module.percent_text(1.0), "100%")
        # In whole percent, as GNOME Settings shows Mutter's fractional scales
        self.assertEqual(window_module.percent_text(1.7391304347826086), "174%")
        self.assertEqual(window_module.percent_text(2.2222222), "222%")


class InstallTest(WindowTestCase):
    def setUp(self):
        super().setUp()
        self.tools = {"systemctl": "/usr/bin/systemctl", "loginctl": "/usr/bin/loginctl"}
        patcher = mock.patch.object(window_module.shutil, "which", side_effect=lambda tool: self.tools.get(tool))
        patcher.start()
        self.addCleanup(patcher.stop)

    def click_install(self, window, text=None):
        if text is not None:
            window.modes_entry.set_text(text)

        window.install_button.emit("clicked")

    def test_generates_edid_and_runs_installer_with_pkexec(self):
        window = self.window()
        self.click_install(window)
        (process,) = fake_gi.Subprocess.created
        written = Path(process.command[-2])

        self.assertEqual(process.command[:3], ["pkexec", "bash", str(edid_setup.INSTALL_SCRIPT)])
        self.assertEqual(process.command[-1], "HDMI-A-1")
        self.assertEqual(written.name, "virtual-monitor.bin")
        self.assertTrue(written.parent.name.startswith("edid-"))
        self.assertEqual(written.read_bytes(), edid.generate(list(edid.DEFAULT_MODES))[1])
        self.assertEqual(process.flags, 3)
        self.assertFalse(window.install_button.sensitive)

    def test_uses_modes_typed_by_the_user(self):
        window = self.window()
        self.click_install(window, "  1920x1080@148.5   1280x720@74.25 ")
        written = Path(fake_gi.Subprocess.created[0].command[-2])

        self.assertEqual(written.read_bytes(), edid.generate(["1920x1080@148.5", "1280x720@74.25"])[1])

    def test_modes_without_clock_install_on_safe_clocks(self):
        window = self.window()
        self.click_install(window, "2360x1640 1920x1200")
        written = Path(fake_gi.Subprocess.created[0].command[-2])

        self.assertEqual(written.read_bytes(), edid.generate(["2360x1640@297", "1920x1200@200"])[1])

    def test_invalid_modes_show_toast_without_running_anything(self):
        for text, message in (("", "at least one mode"), ("3440x1440@x", "Invalid mode"), ("100x100", "No safe clock"), ("9000x1@100", "Resolution")):
            with self.subTest(text=text):
                window = self.window()
                self.click_install(window, text)
                self.assertIn(message, reports()[-1])
                self.assertTrue(reports()[-1].startswith("Invalid EDID: "))
                self.assertEqual(fake_gi.Subprocess.created, [])
                self.assertTrue(window.install_button.sensitive)

    def test_an_edid_that_cannot_be_written_says_so_without_running_anything(self):
        window = self.window()
        with mock.patch("pathlib.Path.write_bytes", side_effect=OSError(30, "Read-only file system")):
            self.click_install(window)

        self.assertEqual(reports()[-1], "Cannot write the EDID file, so nothing changed: [Errno 30] Read-only file system")
        self.assertEqual(fake_gi.Subprocess.created, [])
        self.assertTrue(window.install_button.sensitive)

    def test_without_free_output_says_so_without_running_anything(self):
        self.output = None
        window = self.window()
        with mock.patch.object(edid_setup, "external_outputs", return_value=[("HDMI-A-1", "connected")]):
            self.click_install(window)

        self.assertEqual(reports()[-1], window_module.NO_FREE_OUTPUT)
        self.assertEqual(fake_gi.Subprocess.created, [])

    def test_without_external_output_says_so(self):
        self.output = None
        window = self.window()
        with mock.patch.object(edid_setup, "external_outputs", return_value=[]):
            self.click_install(window)

        self.assertEqual(reports()[-1], window_module.NO_EXTERNAL_OUTPUT)
        self.assertEqual(fake_gi.Subprocess.created, [])

    def test_installs_on_a_virtual_machines_output_with_the_first_mode_at_boot(self):
        self.output = "Virtual-1"
        window = self.window()
        self.click_install(window, "2560x1440 1920x1080")
        (process,) = fake_gi.Subprocess.created

        self.assertEqual(process.command[-2:], ["Virtual-1", edid_setup.boot_mode(edid.parse_mode("2560x1440"))])
        self.assertEqual(Path(process.command[-3]).read_bytes(), edid.generate(["2560x1440", "1920x1080"])[1])

    def test_install_row_names_the_output(self):
        self.assertEqual(window_module.install_subtitle("DP-1"), "On DP-1. Asks for the administrator password.")
        self.assertEqual(window_module.install_subtitle(None), "No output for the virtual monitor.")
        window = self.window()
        view = window.edid_page.constructor_properties["child"]
        (group,) = view.content.children
        self.assertEqual(group.children[2].constructor_properties["subtitle"], "On HDMI-A-1. Asks for the administrator password.")

    def test_editing_the_modes_while_installing_keeps_install_off(self):
        window = self.window()
        self.click_install(window)
        window.modes_entry.set_text("1920x1080@148.5")
        window.modes_entry.emit("changed")

        self.assertFalse(window.install_button.sensitive)
        self.assertEqual(window.install_button.label, "Install")
        fake_gi.Subprocess.created[0].finish(status=1, output="Failed\n")
        self.assertTrue(window.install_button.sensitive)

    def test_other_size_stays_off_while_installing(self):
        window = self.window()
        self.click_install(window)

        self.assertFalse(window.size_entry.sensitive)
        window.refresh()
        self.assertFalse(window.size_entry.sensitive)
        fake_gi.Subprocess.created[0].finish(status=126, output=PKEXEC_DISMISSED)
        self.assertTrue(window.size_entry.sensitive)

    def test_the_edid_file_goes_once_install_edid_ends(self):
        window = self.window()
        self.click_install(window)
        written = Path(fake_gi.Subprocess.created[0].command[-2])
        self.assertTrue(written.is_file())

        fake_gi.Subprocess.created[0].finish(status=0, output="Done\n")
        self.assertFalse(written.parent.exists())

    def test_install_without_an_authentication_agent_points_to_the_terminal(self):
        window = self.window()
        self.click_install(window, " 2360x1640   1920x1200@200 ")
        fake_gi.Subprocess.created[0].finish(status=127, output=PKEXEC_NO_AGENT)

        command = "virtual-monitor --install-edid --modes '2360x1640 1920x1200@200'"
        self.assertEqual(reports(), [window_module.NO_AUTHENTICATION_AGENT.format(command=command)])
        self.assertEqual(questions(), [])

    def test_the_window_stays_open_while_a_script_runs(self):
        window = self.window()
        self.assertIs(window.emit("close-request"), False)
        self.assertEqual(messages(window), [])

        self.click_install(window)
        self.assertIs(window.emit("close-request"), True)
        self.assertEqual(reports(), [window_module.WAIT_TO_CLOSE])

        # Closing again closes the dialog that says why, and the window stays
        self.assertIs(window.emit("close-request"), True)
        self.assertEqual(reports(), [window_module.WAIT_TO_CLOSE])
        self.assertIs(window.emit("close-request"), True)
        self.assertEqual(reports(), [window_module.WAIT_TO_CLOSE, window_module.WAIT_TO_CLOSE])

        fake_gi.Subprocess.created[0].finish(status=1, output="Failed\n")
        self.assertIs(window.emit("close-request"), True)
        self.assertIs(window.emit("close-request"), True)
        self.assertIs(window.emit("close-request"), False)

    def test_closing_while_a_script_runs_and_keep_is_asked_goes_back_and_stays(self):
        # libadwaita closes the question first, with Go back; the next close finds the script running
        window = self.window()
        self.click_install(window)
        window.mode_rows[0].emit("activated")
        dialog = window.pending.dialog

        self.assertIs(window.emit("close-request"), True)
        self.assertTrue(dialog.closed)
        self.assertIsNone(window.pending)
        self.assertEqual(self.backend.applied, [("HDMI-1", "3440x1440@59.24"), ("HDMI-1", "2560x1080@59.98")])
        self.assertEqual(reports(), [])

        self.assertIs(window.emit("close-request"), True)
        self.assertEqual(reports(), [window_module.WAIT_TO_CLOSE])
        self.assertEqual(len(self.backend.applied), 2)

    def test_the_window_stays_open_while_set_edid_runs(self):
        window = self.window()
        window.size_entry.set_text("2880x1800")
        window.size_entry.emit("apply")

        self.assertIs(window.emit("close-request"), True)
        self.assertEqual(reports(), [window_module.WAIT_TO_CLOSE])
        fake_gi.Subprocess.created[0].finish(0)
        self.assertIs(window.emit("close-request"), True)
        self.assertIs(window.emit("close-request"), False)

    def test_cancelled_install(self):
        window = self.window()
        self.click_install(window)
        fake_gi.Subprocess.created[0].finish(status=126, output=PKEXEC_DISMISSED)

        self.assertTrue(window.install_button.sensitive)
        self.assertEqual(reports()[-1], "Cancelled: the EDID did not change")
        self.assertEqual(questions(), [])

    def test_install_not_authorized(self):
        window = self.window()
        self.click_install(window)
        fake_gi.Subprocess.created[0].finish(status=127, output=PKEXEC_NOT_AUTHORIZED)

        self.assertTrue(window.install_button.sensitive)
        self.assertEqual(reports()[-1], "Not authorized: the EDID did not change")
        self.assertEqual(questions(), [])

    def test_failed_install_says_why(self):
        window = self.window()
        self.click_install(window)
        fake_gi.Subprocess.created[0].finish(status=1, output="Checking the boot setup\nNo supported boot setup found\n")

        self.assertEqual(reports()[-1], "Failed: No supported boot setup found")
        self.assertEqual(questions(), [])

    def test_subprocess_error_counts_as_failure(self):
        window = self.window()
        self.click_install(window)
        fake_gi.Subprocess.created[0].finish(error="pkexec not found")

        self.assertEqual(reports()[-1], "Failed: pkexec not found")

    def successful_install(self):
        window = self.window()
        self.click_install(window)
        fake_gi.Subprocess.created[0].finish(status=0, output="Done\n")
        (dialog,) = fake_gi.AlertDialog.created
        return window, dialog.constructor_properties, dialog

    def test_success_asks_to_reboot(self):
        window, properties, dialog = self.successful_install()

        self.assertTrue(window.install_button.sensitive)
        self.assertEqual(properties, {"heading": "EDID installed", "body": "Restart for it to take effect. Restart now?"})
        self.assertEqual(dialog.responses, [("later", "Later"), ("reboot", "Restart")])
        self.assertEqual(dialog.appearances, {"reboot": "destructive"})
        self.assertEqual(dialog.presented_on, [window])

    def test_success_marks_the_new_edid_as_installed(self):
        window = self.window()
        self.click_install(window)
        self.installed.write_bytes(Path(fake_gi.Subprocess.created[0].command[-2]).read_bytes())
        fake_gi.Subprocess.created[0].finish(status=0, output="Done\n")

        self.assertEqual(window.install_button.label, "Installed")
        self.assertFalse(window.install_button.sensitive)

    def test_reboot_response_reboots(self):
        window, _properties, dialog = self.successful_install()
        dialog.emit("response", "reboot")

        self.assertEqual(fake_gi.Subprocess.created[-1].command, ("systemctl", "reboot"))
        messages_before = messages(window)
        fake_gi.Subprocess.created[-1].finish(status=0)
        self.assertEqual(messages(window), messages_before)

    def test_a_refused_reboot_says_so(self):
        window, _properties, dialog = self.successful_install()
        dialog.emit("response", "reboot")
        fake_gi.Subprocess.created[-1].finish(status=1, output="Access denied\n")

        self.assertEqual(reports()[-1], "Could not restart (Access denied); restart the computer yourself")

    def test_a_reboot_command_that_cannot_run_says_so(self):
        window, _properties, dialog = self.successful_install()
        fake_gi.Subprocess.missing.add("systemctl")
        dialog.emit("response", "reboot")

        self.assertIn("Could not restart (Failed to execute child process", reports()[-1])

    def test_without_systemd_restarts_through_loginctl(self):
        # elogind on Void, Alpine or Devuan
        del self.tools["systemctl"]
        _window, properties, dialog = self.successful_install()
        dialog.emit("response", "reboot")

        self.assertEqual(properties, {"heading": "EDID installed", "body": "Restart for it to take effect. Restart now?"})
        self.assertEqual(fake_gi.Subprocess.created[-1].command, ("loginctl", "reboot"))

    def test_without_a_reboot_command_only_says_to_restart(self):
        self.tools = {}
        window, properties, dialog = self.successful_install()

        self.assertEqual(properties, {"heading": "EDID installed", "body": "Restart the computer for it to take effect."})
        self.assertEqual(dialog.responses, [("close", "OK")])
        self.assertEqual(dialog.presented_on, [window])
        self.assertEqual(questions(), [])
        self.assertEqual(len(fake_gi.Subprocess.created), 1)

    def test_later_response_does_nothing(self):
        _window, _properties, dialog = self.successful_install()
        dialog.emit("response", "later")
        self.assertEqual(len(fake_gi.Subprocess.created), 1)


class RunAsyncTest(unittest.TestCase):
    def setUp(self):
        fake_gi.install()
        self.results = []

    def start(self):
        window_module.run_async(["true"], lambda succeeded, text: self.results.append((succeeded, text)))
        return fake_gi.Subprocess.created[-1]

    def test_success_passes_the_status_and_output(self):
        self.start().finish(status=0, output="pronto")
        self.assertEqual(self.results, [(0, "pronto")])

    def test_failure_passes_the_exit_status(self):
        self.start().finish(status=126, output="error")
        self.assertEqual(self.results, [(126, "error")])

    def test_no_output_is_empty_text(self):
        self.start().finish(status=0, output=b"")
        self.assertEqual(self.results, [(0, "")])

    def test_output_that_is_not_utf8_still_gives_the_status(self):
        # A script in a Latin-1 locale prints é as one byte
        self.start().finish(status=1, output=b"Falha: n\xe3o h\xe1 sa\xedda\n")
        self.assertEqual(self.results, [(1, "Falha: n\ufffdo h\ufffd sa\ufffdda\n")])

    def test_output_is_read_as_bytes(self):
        process = self.start()
        self.assertEqual(process.flags, 3)
        process.finish(status=0, output="Concluído\n")
        self.assertEqual(self.results, [(0, "Concluído\n")])

    def test_glib_error_has_no_exit_status(self):
        self.start().finish(status=0, error="failed to read")
        self.assertEqual(self.results, [(None, "failed to read")])

    def test_a_program_that_is_not_installed_fails_at_once(self):
        fake_gi.Subprocess.missing.add("pkexec")
        window_module.run_async(["pkexec", "bash"], lambda succeeded, text: self.results.append((succeeded, text)))

        self.assertEqual(self.results, [(None, "Failed to execute child process “pkexec” (No such file or directory)")])
        self.assertEqual(fake_gi.Subprocess.created, [])


class ApplicationTest(WindowTestCase):
    def test_activate_creates_and_presents_window_once(self):
        application = window_module.VirtualMonitorApplication()

        self.assertEqual(application.application_id, "br.app.VirtualMonitor")
        application.do_activate()
        window = application.props.active_window
        self.assertIsInstance(window, window_module.Window)
        application.do_activate()
        self.assertIs(application.props.active_window, window)
        self.assertEqual(window.presented_on, [None, None])

    def test_run_without_display_explains_and_fails(self):
        fake_gi.Gtk.displays[0] = False
        applications_before = len(fake_gi.Application.created)
        error_output = io.StringIO()
        with contextlib.redirect_stderr(error_output):
            self.assertEqual(window_module.run(), 1)

        self.assertEqual(error_output.getvalue(), window_module.NO_DISPLAY + "\n")
        self.assertEqual(len(fake_gi.Application.created), applications_before)
        self.assertEqual(fake_gi.GLib.program_names, [])

    def test_run_with_an_old_libadwaita_explains_and_fails(self):
        error_output = io.StringIO()
        for found in (4, 2):
            fake_gi.Adw.minor_versions[0] = found
            with self.subTest(found=found), contextlib.redirect_stderr(error_output):
                self.assertEqual(window_module.run(), 1)

        self.assertEqual(
            error_output.getvalue().splitlines(),
            [window_module.OLD_ADWAITA.format(needed=5, found=found) for found in (4, 2)],
        )
        self.assertIn("libadwaita 1.5 or newer, and this system has 1.4.", error_output.getvalue())
        self.assertEqual(fake_gi.GLib.program_names, [])

    def test_run(self):
        self.assertEqual(window_module.run(), 0)
        application = fake_gi.Application.created[-1]

        self.assertIsInstance(application, window_module.VirtualMonitorApplication)
        self.assertEqual(application.run_arguments, [])
        self.assertEqual(fake_gi.GLib.program_names, ["virtual-monitor"])
        self.assertEqual(fake_gi.Gtk.Window.default_icons, ["virtual-monitor"])
        self.assertIsInstance(application.props.active_window, window_module.Window)


if __name__ == "__main__":
    unittest.main()
