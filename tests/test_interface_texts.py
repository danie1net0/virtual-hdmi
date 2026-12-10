"""What the user reads (options, help, hints, window labels) against tests/snapshots/*.txt.

After changing a text on purpose, run with UPDATE_SNAPSHOTS=1 and check the diff.
"""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import fake_gi

fake_gi.install()

from virtual_monitor import __version__, cli, displays, edid, edid_setup  # noqa: E402
from virtual_monitor import window as window_module  # noqa: E402

SNAPSHOTS = Path(__file__).resolve().parent / "snapshots"


def parser_lines(parser):
    lines = [f"prog: {parser.prog}", f"description: {parser.description}"]
    for action in parser._actions:
        name = ", ".join(action.option_strings) or action.dest
        version = getattr(action, "version", None)
        lines.append(f"{name}: help={action.help!r} metavar={action.metavar!r} choices={action.choices!r} default={action.default!r}")
        lines.append(f"{name}: version={version!r}".replace(__version__, "VERSION"))

    return lines


def widget_lines(widget, depth=0):
    """Title, subtitle, description and label of the widget and everything under it."""
    lines = []
    values = {**widget.constructor_properties, "subtitle": widget.subtitle, "label": widget.label}
    texts = [f"{key}={values[key]!r}" for key in ("title", "subtitle", "description", "label") if values.get(key)]
    if texts:
        lines.append("  " * depth + f"{type(widget).__name__}: " + " ".join(texts))

    children = [*widget.children, *widget.suffixes, *widget.top_bars]
    children.extend(child for child in (widget.child, widget.content, widget.constructor_properties.get("child")) if child is not None)
    for child in children:
        lines.extend(widget_lines(child, depth + 1))

    return lines


class SnapshotTestCase(unittest.TestCase):
    def assert_snapshot(self, name, lines):
        path = SNAPSHOTS / f"{name}.txt"
        text = "\n".join(lines) + "\n"
        if os.environ.get("UPDATE_SNAPSHOTS") == "1":
            path.write_text(text)

        self.assertEqual(text, path.read_text())


class InterfaceTextsTest(SnapshotTestCase):
    def test_terminal_options(self):
        self.assert_snapshot("terminal-options", parser_lines(cli.build_parser()))

    def test_edid_options(self):
        self.assert_snapshot("edid-options", parser_lines(edid.build_parser()))

    def test_messages_and_constants(self):
        values = {
            "cli.EDID_HINT": cli.EDID_HINT,
            "cli.NO_FREE_OUTPUT": cli.NO_FREE_OUTPUT,
            "cli.NO_EXTERNAL_OUTPUT": cli.NO_EXTERNAL_OUTPUT,
            "cli.SESSION_HINT": cli.SESSION_HINT,
            "cli.NO_ELEVATION": cli.NO_ELEVATION,
            "cli.ELEVATION_TOOLS": cli.ELEVATION_TOOLS,
            "cli.SCALE_CONFLICTS": cli.SCALE_CONFLICTS,
            "cli.UNSUPPORTED_SCALE": cli.UNSUPPORTED_SCALE,
            "displays.MUTTER": displays.MUTTER,
            "displays.KERNEL_COMMAND_LINE": str(displays.KERNEL_COMMAND_LINE),
            "displays.COMMAND_TIMEOUT_SECONDS": displays.COMMAND_TIMEOUT_SECONDS,
            "displays.APPLY_TIMEOUT_SECONDS": displays.APPLY_TIMEOUT_SECONDS,
            "displays.MUTTER_TEMPORARY": displays.MUTTER_TEMPORARY,
            "displays.MUTTER_LOGICAL_LAYOUT": displays.MUTTER_LOGICAL_LAYOUT,
            "displays.MUTTER_PHYSICAL_LAYOUT": displays.MUTTER_PHYSICAL_LAYOUT,
            "displays.MUTTER_LAYOUT_MODE_TYPE": displays.MUTTER_LAYOUT_MODE_TYPE,
            "displays.MUTTER_QUARTER_TURNS": displays.MUTTER_QUARTER_TURNS,
            "displays.XFCE_SETTINGS_DAEMON": displays.XFCE_SETTINGS_DAEMON,
            "displays.PROCESSES": str(displays.PROCESSES),
            "displays.KWIN_PROCESSES": displays.KWIN_PROCESSES,
            "edid.CLOCK_STEP_KHZ": edid.CLOCK_STEP_KHZ,
            "edid.MINIMUM_PIXELS": edid.MINIMUM_PIXELS,
            "edid.SIZE_TOO_SMALL": edid.SIZE_TOO_SMALL,
            "edid.MINIMUM_CLOCK_KHZ": edid.MINIMUM_CLOCK_KHZ,
            "edid.MAXIMUM_CLOCK_KHZ": edid.MAXIMUM_CLOCK_KHZ,
            "edid.CLOCK_TOO_LOW": edid.CLOCK_TOO_LOW,
            "edid.CLOCK_TOO_HIGH": edid.CLOCK_TOO_HIGH,
            "edid.TMDS_STEP_KHZ": edid.TMDS_STEP_KHZ,
            "edid.MINIMUM_TMDS_KHZ": edid.MINIMUM_TMDS_KHZ,
            "edid_setup.NOT_INSTALLED": edid_setup.NOT_INSTALLED,
            "edid_setup.VIRTUAL_MACHINE": edid_setup.VIRTUAL_MACHINE,
            "edid_setup.NOT_VIRTUAL_OUTPUT": edid_setup.NOT_VIRTUAL_OUTPUT,
            "edid_setup.WAIT_ATTEMPTS": edid_setup.WAIT_ATTEMPTS,
            "edid_setup.WAIT_MILLISECONDS": edid_setup.WAIT_MILLISECONDS,
            "edid_setup.WRITE_FAILED": edid_setup.WRITE_FAILED,
            "window.EDID_HELP": window_module.EDID_HELP,
            "window.NO_AUTHENTICATION_AGENT": window_module.NO_AUTHENTICATION_AGENT,
            "window.NO_FREE_OUTPUT": window_module.NO_FREE_OUTPUT,
            "window.NO_EXTERNAL_OUTPUT": window_module.NO_EXTERNAL_OUTPUT,
            "window.NO_DISPLAY": window_module.NO_DISPLAY,
            "window.OLD_ADWAITA": window_module.OLD_ADWAITA,
            "window.PKEXEC_FAILURES": window_module.PKEXEC_FAILURES,
            "window.ADWAITA_MINOR_VERSION": window_module.ADWAITA_MINOR_VERSION,
            "window.REVERT_SECONDS": window_module.REVERT_SECONDS,
            "window.SCALES": window_module.SCALES,
            "window.scale_choices(any scale, 1.3)": window_module.scale_choices(displays.Mode("a", 1920, 1080, 60.0, True, True), 1.3),
            "window.scale_choices(Mutter's whole scales, None)": window_module.scale_choices(
                displays.Mode("a", 1920, 1080, 60.0, True, True, (1.0, 2.0)), None
            ),
            "window.scale_choices(Mutter's fractional scales, None)": window_module.scale_choices(
                displays.Mode("a", 1920, 1080, 60.0, True, True, (1.0, 1.25, 1.5, 1.7391304347826086, 2.0)), None
            ),
            "window.rate_text(a fixed rate)": window_module.rate_text(displays.Mode("a", 1920, 1080, 60.0, True, True)),
            "window.rate_text(a variable rate)": window_module.rate_text(displays.Mode("a+vrr", 1920, 1080, 60.0, True, True, (), True)),
            "window.SIZE_HELP": window_module.SIZE_HELP,
            "window.WAIT_TO_CLOSE": window_module.WAIT_TO_CLOSE,
            "window.INSTALLED": window_module.INSTALLED,
            "window.RESTART_NOW": window_module.RESTART_NOW,
            "window.RESTART_YOURSELF": window_module.RESTART_YOURSELF,
            "window.REBOOT_COMMANDS": window_module.REBOOT_COMMANDS,
            "window.install_terminal_command(['2360x1640', '1920x1200@200'])": window_module.install_terminal_command(["2360x1640", "1920x1200@200"]),
        }
        self.assert_snapshot("messages", [f"{name} = {value!r}" for name, value in values.items()])


class WindowTextsTest(SnapshotTestCase):
    def test_window_labels(self):
        fake_gi.install()
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        patches = [
            mock.patch.dict("os.environ", {"XDG_CONFIG_HOME": temporary.name}),
            mock.patch.object(displays, "detect", return_value=None),
            mock.patch.object(displays, "command_line_connector", return_value=None),
            mock.patch.object(window_module.edid_setup, "target_output", return_value="HDMI-A-1"),
            mock.patch.object(edid, "INSTALLED", Path(temporary.name) / "none.bin"),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

        window = window_module.Window(fake_gi.Adw.Application("test"))

        self.assert_snapshot("window", widget_lines(window))


if __name__ == "__main__":
    unittest.main()
