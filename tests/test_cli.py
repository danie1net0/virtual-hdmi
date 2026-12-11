import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from virtual_monitor import __version__, choice, cli, displays


def mode(mode_id, current=False, preferred=False, scales=(), variable_rate=False):
    width, height = mode_id.split("@")[0].split("x")
    refresh = float(mode_id.split("@")[1].split("+")[0])
    return displays.Mode(mode_id, int(width), int(height), refresh, current, preferred, scales, variable_rate)


def variable_rate_modes(current_id):
    """The modes Mutter lists for a monitor with VRR: each one, then its VRR copy, of the same size and rate."""
    modes = []
    for mode_id in ("3440x1440@59.24", "2560x1080@59.98", "1920x1080@60.00"):
        modes.append(mode(mode_id, current=mode_id == current_id))
        modes.append(mode(f"{mode_id}+vrr", current=f"{mode_id}+vrr" == current_id, variable_rate=True))

    return modes


class Backend(displays.Backend):
    name = "Fake (test)"

    def __init__(self, outputs, error=None):
        self._outputs = outputs
        self.error = error
        self.applied = []

    def outputs(self):
        return self._outputs

    def apply(self, change):
        if self.error:
            raise self.error

        self.applied.append((change.connector, change.mode_id))
        self.last_change = change


class AddingBackend(Backend):
    """A Backend whose display tool adds modes, as xrandr: add_mode lists a mode of the timing's size,
    unless lists_added is False."""

    adds_modes = True

    def __init__(self, outputs, lists_added=True):
        super().__init__(outputs)
        self.lists_added = lists_added
        self.added = []

    def add_mode(self, connector, timing):
        self.added.append((connector, timing))
        if self.lists_added:
            self._outputs[connector].append(mode(f"{timing.width}x{timing.height}@{timing.refresh:.2f}"))


class CliTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        patches = [
            mock.patch.dict("os.environ", {"XDG_CONFIG_HOME": str(Path(temporary.name))}),
            mock.patch.object(displays, "command_line_connector", return_value="HDMI-A-1"),
            mock.patch("shutil.which", side_effect=lambda tool: self.tools.get(tool)),
            # Not the outputs of the machine that runs the tests
            mock.patch.object(cli.edid_setup, "current_timings", return_value=[]),
            mock.patch.object(cli.edid_setup, "virtual_output", side_effect=lambda *_arguments: self.virtual_output),
        ]
        self.virtual_output = None
        self.tools = {"sudo": "/usr/bin/sudo", "doas": "/usr/bin/doas"}
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

        self.backend = Backend(
            {"HDMI-1": [mode("3440x1440@59.24", preferred=True), mode("2560x1080@59.98", current=True), mode("1920x1080@60.00")]}
        )

    def run_cli(self, command_line_arguments, backend="default", reasons=()):
        if backend == "default":
            backend = self.backend

        standard_output, error_output = io.StringIO(), io.StringIO()
        with mock.patch.object(displays, "survey", return_value=(backend, list(reasons))):
            code = cli.main(command_line_arguments, standard_output, error_output)

        return code, standard_output.getvalue(), error_output.getvalue()

    def test_list(self):
        code, standard_output, error_output = self.run_cli(["--list"])
        self.assertEqual((code, error_output), (0, ""))
        self.assertEqual(
            standard_output.splitlines(),
            [
                "session: Fake (test)",
                "connector: HDMI-1  (EDID at boot: HDMI-A-1)",
                " + 3440x1440@59.24  3440x1440  59.240 Hz",
                "*  2560x1080@59.98  2560x1080  59.980 Hz",
                "   1920x1080@60.00  1920x1080  60.000 Hz",
            ],
        )

    def test_list_with_an_unreadable_edid_finds_the_virtual_monitor_by_name(self):
        self.backend._outputs = {"DP-1": [mode("1920x1080@60.00", current=True)], **self.backend._outputs}
        self.backend.edid_connectors = mock.Mock(side_effect=displays.DisplayError("xrandr --verbose: Can't open display :0"))

        code, standard_output, error_output = self.run_cli(["--list"])

        self.assertEqual((code, error_output), (0, ""))
        self.assertEqual(standard_output.splitlines()[1], "connector: HDMI-1  (EDID at boot: HDMI-A-1)")

    def test_no_session_without_display_says_to_log_in(self):
        environment = {key: value for key, value in os.environ.items() if key not in ("DISPLAY", "WAYLAND_DISPLAY")}
        with mock.patch.dict("os.environ", environment, clear=True):
            code, _standard_output, error_output = self.run_cli(["--list"], backend=None, reasons=[])

        self.assertEqual(code, 1)
        self.assertEqual(error_output.splitlines()[-1], cli.SESSION_HINT)

    def test_a_wayland_display_of_an_ended_session_still_says_to_log_in(self):
        with mock.patch.dict("os.environ", {"WAYLAND_DISPLAY": "wayland-1"}), mock.patch.object(
            displays, "wayland_session", return_value=False
        ):
            code, _standard_output, error_output = self.run_cli(["--list"], backend=None, reasons=[])

        self.assertEqual(code, 1)
        self.assertEqual(error_output.splitlines()[-1], cli.SESSION_HINT)

    def test_no_connected_output_suggests_the_virtual_edid(self):
        reasons = [("COSMIC (cosmic-randr)", "no connected output"), ("X11 (xrandr)", "DISPLAY is not set")]
        with mock.patch.object(displays, "wayland_session", return_value=True):
            code, _standard_output, error_output = self.run_cli(["--list"], backend=None, reasons=reasons)

        self.assertEqual(code, 1)
        self.assertEqual(error_output.splitlines()[-1], cli.EDID_HINT)

    def run_auto_login(self, command_line_arguments, environment, effective_user_id=1000):
        with mock.patch.object(cli.subprocess, "call", return_value=4) as call, mock.patch(
            "os.geteuid", return_value=effective_user_id
        ), mock.patch.dict("os.environ", environment), mock.patch("getpass.getuser", return_value="daniel"), mock.patch.object(
            displays, "survey"
        ) as survey:
            code = cli.main(command_line_arguments, io.StringIO(), io.StringIO())

        survey.assert_not_called()
        return code, call.call_args.args[0]

    def test_auto_login_turns_it_on_for_the_user_with_sudo(self):
        code, command_line_arguments = self.run_auto_login(["--auto-login"], {"SUDO_USER": ""})

        self.assertEqual(code, 4)
        self.assertEqual(command_line_arguments, ["sudo", "bash", str(cli.AUTO_LOGIN_SCRIPT), "daniel", "on"])

    def test_auto_login_on_by_name(self):
        code, command_line_arguments = self.run_auto_login(["--auto-login", "on"], {"SUDO_USER": ""})

        self.assertEqual(code, 4)
        self.assertEqual(command_line_arguments[-1], "on")

    def test_auto_login_off_under_sudo_keeps_the_real_user(self):
        _code, command_line_arguments = self.run_auto_login(["--auto-login", "off"], {"SUDO_USER": "maria"}, effective_user_id=0)
        self.assertEqual(command_line_arguments, ["bash", str(cli.AUTO_LOGIN_SCRIPT), "maria", "off"])

    def test_auto_login_through_doas_where_there_is_no_sudo(self):
        del self.tools["sudo"]
        code, command_line_arguments = self.run_auto_login(["--auto-login"], {"SUDO_USER": "", "DOAS_USER": ""})

        self.assertEqual(code, 4)
        self.assertEqual(command_line_arguments, ["doas", "bash", str(cli.AUTO_LOGIN_SCRIPT), "daniel", "on"])

    def test_auto_login_under_doas_keeps_the_real_user(self):
        _code, command_line_arguments = self.run_auto_login(
            ["--auto-login", "off"], {"SUDO_USER": "", "DOAS_USER": "maria"}, effective_user_id=0
        )
        self.assertEqual(command_line_arguments, ["bash", str(cli.AUTO_LOGIN_SCRIPT), "maria", "off"])

    def test_without_sudo_or_doas_the_commands_that_need_root_say_so(self):
        self.tools = {}
        for command_line_arguments in (["--auto-login"], ["--install-edid"], ["--size", "2880x1800"]):
            with self.subTest(arguments=command_line_arguments), mock.patch.object(cli.subprocess, "call") as call, mock.patch(
                "os.geteuid", return_value=1000
            ):
                code, _standard_output, error_output = self.run_cli(command_line_arguments)

            self.assertEqual((code, error_output), (1, cli.NO_ELEVATION + "\n"))
            call.assert_not_called()

    def test_auto_login_script_ships_with_the_app(self):
        self.assertTrue(cli.AUTO_LOGIN_SCRIPT.is_file())

    def test_auto_login_refuses_other_states(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            cli.parse_arguments(["--auto-login", "maybe"])

    def run_install(self, command_line_arguments, target="HDMI-A-1", code=0):
        standard_output, error_output = io.StringIO(), io.StringIO()
        with mock.patch.object(cli.edid_setup, "target_output", return_value=target), mock.patch.object(
            cli.subprocess, "call", return_value=code
        ) as call, mock.patch.object(displays, "survey") as survey:
            result = cli.main(command_line_arguments, standard_output, error_output)

        survey.assert_not_called()
        return result, standard_output.getvalue(), error_output.getvalue(), call

    def test_install_edid_on_the_picked_output_with_sudo(self):
        with mock.patch("os.geteuid", return_value=1000):
            code, standard_output, error_output, call = self.run_install(["--install-edid"])

        self.assertEqual((code, standard_output, error_output), (0, "Installing the virtual monitor on HDMI-A-1\n", ""))
        command_line_arguments = call.call_args.args[0]
        self.assertEqual(command_line_arguments[:3], ["sudo", "bash", str(cli.edid_setup.INSTALL_SCRIPT)])
        self.assertEqual(command_line_arguments[-1], "HDMI-A-1")
        self.addCleanup(Path(command_line_arguments[-2]).parent.rmdir)
        self.addCleanup(Path(command_line_arguments[-2]).unlink)
        self.assertEqual(Path(command_line_arguments[-2]).read_bytes(), cli.edid.generate(list(cli.edid.DEFAULT_MODES))[1])

    def test_install_edid_as_root_skips_sudo_and_passes_the_exit_status(self):
        with mock.patch("os.geteuid", return_value=0):
            code, _standard_output, _error_output, call = self.run_install(["--install-edid", "--output", "DP-1", "--modes", "1920x1080"], code=3)

        command_line_arguments = call.call_args.args[0]
        self.addCleanup(Path(command_line_arguments[-2]).parent.rmdir)
        self.addCleanup(Path(command_line_arguments[-2]).unlink)
        self.assertEqual(code, 3)
        self.assertEqual(command_line_arguments[0], "bash")
        self.assertEqual(command_line_arguments[-1], "DP-1")
        self.assertEqual(Path(command_line_arguments[-2]).read_bytes(), cli.edid.generate(["1920x1080"])[1])

    def test_install_edid_without_free_output(self):
        with mock.patch.object(cli.edid_setup, "external_outputs", return_value=[("HDMI-A-1", "connected")]):
            code, _standard_output, error_output, call = self.run_install(["--install-edid"], target=None)

        self.assertEqual((code, error_output), (1, cli.NO_FREE_OUTPUT + "\n"))
        call.assert_not_called()

    def test_install_edid_without_external_output(self):
        with mock.patch.object(cli.edid_setup, "external_outputs", return_value=[]):
            code, _standard_output, error_output, call = self.run_install(["--install-edid"], target=None)

        self.assertEqual((code, error_output), (1, cli.NO_EXTERNAL_OUTPUT + "\n"))
        call.assert_not_called()

    def test_install_edid_on_a_virtual_machines_output_gives_the_first_mode_at_boot(self):
        code, standard_output, error_output, call = self.run_install(["--install-edid", "--modes", "2560x1440 1920x1080"], target="Virtual-1")

        self.addCleanup(cli.edid_setup.remove_edids)
        self.assertEqual((code, standard_output, error_output), (0, "Installing the virtual monitor on Virtual-1\n", ""))
        command = call.call_args.args[0]
        self.assertEqual(command[-2:], ["Virtual-1", cli.edid_setup.boot_mode(cli.edid.parse_mode("2560x1440"))])
        self.assertEqual(Path(command[-3]).read_bytes(), cli.edid.generate(["2560x1440", "1920x1080"])[1])

    def test_install_edid_that_cannot_be_written(self):
        with mock.patch("tempfile.mkdtemp", side_effect=OSError(28, "No space left on device")):
            code, standard_output, error_output, call = self.run_install(["--install-edid"])

        self.assertEqual((code, standard_output), (1, ""))
        self.assertEqual(error_output, "Cannot write the EDID file, so nothing changed: [Errno 28] No space left on device\n")
        call.assert_not_called()

    def test_install_edid_with_invalid_modes(self):
        code, _standard_output, error_output, call = self.run_install(["--install-edid", "--modes", "100x100"])

        self.assertEqual(code, 1)
        self.assertEqual(error_output, "Invalid EDID: No safe clock fits 100x100 at 60 Hz\n")
        call.assert_not_called()

    def test_list_without_edid_on_boot(self):
        with mock.patch.object(displays, "command_line_connector", return_value=None):
            _code, standard_output, _error_output = self.run_cli(["--list"])

        self.assertIn("(EDID at boot: no)", standard_output)

    def test_no_session_says_why_each_backend_failed(self):
        reasons = [("GNOME (Mutter)", "GNOME Shell is not running"), ("X11 (xrandr)", "xrandr --query: Can't open display :0")]
        with mock.patch.object(displays, "wayland_session", return_value=True):
            code, standard_output, error_output = self.run_cli(["--list"], backend=None, reasons=reasons)

        self.assertEqual((code, standard_output), (1, ""))
        self.assertEqual(
            error_output.splitlines(),
            [
                "No supported video environment in this session:",
                "  GNOME (Mutter): GNOME Shell is not running",
                "  X11 (xrandr): xrandr --query: Can't open display :0",
            ],
        )

    def test_no_connector(self):
        code, _standard_output, error_output = self.run_cli(["--list"], backend=Backend({}))
        self.assertEqual(code, 1)
        self.assertEqual(error_output, "No monitor connected.\n")

    def test_apply_remembers(self):
        code, standard_output, _error_output = self.run_cli(["--apply", "1920x1080@60.00"])

        self.assertEqual(code, 0)
        self.assertEqual(standard_output, "applied 1920x1080@60.00 on HDMI-1\n")
        self.assertEqual(self.backend.applied, [("HDMI-1", "1920x1080@60.00")])
        self.assertEqual(choice.load()[:2], ("HDMI-1", "1920x1080@60.00"))

    def test_apply_temp_does_not_remember(self):
        code, _standard_output, _error_output = self.run_cli(["--apply", "1920x1080@60.00", "--temp"])

        self.assertEqual(code, 0)
        self.assertEqual(self.backend.applied, [("HDMI-1", "1920x1080@60.00")])
        self.assertIsNone(choice.load())

    def test_apply_failure(self):
        backend = Backend({"HDMI-1": [mode("9x9@1")]}, error=RuntimeError("xrandr: cannot find mode"))
        code, standard_output, error_output = self.run_cli(["--apply", "9x9@1"], backend=backend)

        self.assertEqual((code, standard_output), (1, ""))
        self.assertEqual(error_output, "Failed: xrandr: cannot find mode\n")
        self.assertIsNone(choice.load())

    def test_restore_with_choice(self):
        choice.save("HDMI-1", mode("3440x1440@59.24"))
        code, standard_output, _error_output = self.run_cli(["--restore"])

        self.assertEqual((code, standard_output), (0, ""))
        self.assertEqual(self.backend.applied, [("HDMI-1", "3440x1440@59.24")])

    def test_restore_without_choice_is_quiet(self):
        self.assertEqual(self.run_cli(["--restore"]), (0, "", ""))
        self.assertEqual(self.backend.applied, [])

    def test_restore_reapplies_the_remembered_mode(self):
        choice.save("HDMI-1", mode("3440x1440@59.24"))
        self.assertEqual(self.run_cli(["--restore"]), (0, "", ""))
        self.assertEqual(self.backend.applied, [("HDMI-1", "3440x1440@59.24")])

    def test_restore_of_a_mode_no_longer_listed_fails(self):
        choice.save("HDMI-1", mode("1x1@1"))
        code, _standard_output, error_output = self.run_cli(["--restore"])

        self.assertEqual((code, error_output), (1, "Failed: HDMI-1 no longer lists the remembered mode 1x1@1\n"))
        self.assertEqual(self.backend.applied, [])

    def test_restore_failure(self):
        choice.save("HDMI-1", mode("3440x1440@59.24"))
        self.backend.error = RuntimeError("no output")
        code, _standard_output, error_output = self.run_cli(["--restore"])

        self.assertEqual(code, 1)
        self.assertIn("Failed: no output", error_output)

    def test_next_applies_the_mode_after_the_current_one(self):
        code, standard_output, _error_output = self.run_cli(["--next"])

        self.assertEqual(code, 0)
        self.assertEqual(standard_output, "applied 1920x1080@60.00 on HDMI-1\n")
        self.assertEqual(self.backend.applied, [("HDMI-1", "1920x1080@60.00")])
        self.assertEqual(choice.load()[:2], ("HDMI-1", "1920x1080@60.00"))

    def test_next_wraps_after_the_last_mode(self):
        backend = Backend({"HDMI-1": [mode("3440x1440@59.24"), mode("1920x1080@60.00", current=True)]})
        self.run_cli(["--next", "--temp"], backend=backend)

        self.assertEqual(backend.applied, [("HDMI-1", "3440x1440@59.24")])
        self.assertIsNone(choice.load())

    def test_next_without_current_mode_takes_the_first(self):
        backend = Backend({"HDMI-1": [mode("3440x1440@59.24"), mode("1920x1080@60.00")]})
        self.run_cli(["--next"], backend=backend)
        self.assertEqual(backend.applied[0][1], "3440x1440@59.24")

    def test_next_with_variable_rate_copies_goes_to_the_next_fixed_rate_mode(self):
        # The VRR copy that follows has the same size and rate: going to it would change nothing on screen
        backend = Backend({"HDMI-1": variable_rate_modes("2560x1080@59.98")})
        self.run_cli(["--next", "--temp"], backend=backend)

        self.assertEqual(backend.applied, [("HDMI-1", "1920x1080@60.00")])

    def test_next_on_a_variable_rate_mode_goes_to_the_next_one(self):
        backend = Backend({"HDMI-1": variable_rate_modes("2560x1080@59.98+vrr")})
        self.run_cli(["--next", "--temp"], backend=backend)

        self.assertEqual(backend.applied, [("HDMI-1", "1920x1080@60.00+vrr")])

    def test_next_on_the_last_variable_rate_mode_wraps_to_the_first_one(self):
        backend = Backend({"HDMI-1": variable_rate_modes("1920x1080@60.00+vrr")})
        self.run_cli(["--next", "--temp"], backend=backend)

        self.assertEqual(backend.applied, [("HDMI-1", "3440x1440@59.24+vrr")])

    def test_next_on_the_last_fixed_rate_mode_wraps_to_the_first_one(self):
        backend = Backend({"HDMI-1": variable_rate_modes("1920x1080@60.00")})
        self.run_cli(["--next", "--temp"], backend=backend)

        self.assertEqual(backend.applied, [("HDMI-1", "3440x1440@59.24")])

    def test_next_without_modes_fails(self):
        code, _standard_output, error_output = self.run_cli(["--next"], backend=Backend({"HDMI-1": []}))

        self.assertEqual(code, 1)
        self.assertEqual(error_output, "Failed: the output has no modes\n")

    def test_apply_without_scale_keeps_the_saved_scale(self):
        choice.save_setting(1920, 1080, "scale", 2.0)

        code, _standard_output, _error_output = self.run_cli(["--apply", "1920x1080@60.00"])

        self.assertEqual(code, 0)
        self.assertEqual(choice.size_settings(1920, 1080), {"scale": 2.0})

    def test_apply_with_a_saved_scale_that_is_not_finite_takes_the_automatic_one(self):
        """A hand-edited settings.json may hold NaN or Infinity; the display tool would get --scale nan."""
        for value in (float("nan"), float("inf")):
            with self.subTest(value=value):
                choice.save_setting(1920, 1080, "scale", value)

                code, _standard_output, _error_output = self.run_cli(["--apply", "1920x1080@60.00"])

                self.assertEqual(code, 0)
                self.assertEqual(self.backend.last_change, displays.ModeChange("HDMI-1", "1920x1080@60.00", 1.0))

    def test_without_streams_writes_to_standard_output_and_error(self):
        standard_output, error_output = io.StringIO(), io.StringIO()
        with mock.patch.object(displays, "survey", return_value=(self.backend, [])), contextlib.redirect_stdout(
            standard_output
        ), contextlib.redirect_stderr(error_output):
            listed = cli.main(["--list"])
            self.backend.error = RuntimeError("refused")
            failed = cli.main(["--apply", "1920x1080@60.00"])

        self.assertEqual((listed, failed), (0, 1))
        self.assertIn("session: Fake (test)", standard_output.getvalue())
        self.assertEqual(error_output.getvalue(), "Failed: refused\n")

    def test_scale_works_when_the_first_mode_is_current(self):
        backend = Backend({"HDMI-1": [mode("1920x1080@60.00", current=True), mode("2560x1080@59.98")]})

        code, _standard_output, _error_output = self.run_cli(["--scale", "1.25"], backend=backend)

        self.assertEqual(code, 0)
        self.assertEqual(backend.last_change, displays.ModeChange("HDMI-1", "1920x1080@60.00", 1.25))

    def run_size(self, command_line_arguments, code=0, lists_new_mode=True):
        """Runs --size; the set-edid.sh call returns code and, if lists_new_mode, makes the output list 2880x1800."""

        def set_edid(command):
            if lists_new_mode:
                self.backend.outputs()["HDMI-1"].append(mode("2880x1800@56.30"))

            return code

        with mock.patch.object(cli.subprocess, "call", side_effect=set_edid) as call, mock.patch.object(
            cli.edid_setup.time, "sleep"
        ) as sleep, mock.patch("os.geteuid", return_value=1000):
            result = self.run_cli(command_line_arguments)

        for command in [called.args[0] for called in call.call_args_list]:
            self.addCleanup(Path(command[-2]).parent.rmdir)
            self.addCleanup(Path(command[-2]).unlink)

        return (*result, call, sleep)

    def test_size_of_a_listed_mode_applies_it(self):
        code, standard_output, error_output, call, _sleep = self.run_size(["--size", "1920x1080"])

        self.assertEqual((code, standard_output, error_output), (0, "applied 1920x1080@60.00 on HDMI-1\n", ""))
        self.assertEqual(self.backend.applied, [("HDMI-1", "1920x1080@60.00")])
        self.assertEqual(choice.load()[:2], ("HDMI-1", "1920x1080@60.00"))
        call.assert_not_called()

    def test_size_with_temp_and_scale(self):
        code, _standard_output, _error_output, _call, _sleep = self.run_size(["--size", "1920x1080", "--temp", "--scale", "1.5"])

        self.assertEqual(code, 0)
        self.assertEqual(self.backend.applied, [("HDMI-1", "1920x1080@60.00")])
        self.assertEqual(self.backend.last_change.scale, 1.5)
        self.assertEqual(choice.size_settings(1920, 1080), {"scale": 1.5})
        self.assertIsNone(choice.load())

    def test_invalid_size(self):
        code, standard_output, error_output, call, _sleep = self.run_size(["--size", "2880"])

        self.assertEqual((code, standard_output), (1, ""))
        self.assertEqual(error_output, "Invalid size: Invalid mode: 2880 (use WIDTHxHEIGHT[@MHZ][:HZ])\n")
        call.assert_not_called()

    def test_new_size_needs_the_virtual_monitor(self):
        with mock.patch.object(displays, "command_line_connector", return_value=None):
            code, standard_output, error_output, call, _sleep = self.run_size(["--size", "2880x1800"])

        self.assertEqual((code, standard_output), (1, ""))
        self.assertEqual(error_output, cli.edid_setup.NOT_INSTALLED + "\n")
        call.assert_not_called()
        self.assertEqual(self.backend.applied, [])

    def run_boot_size(self, command_line_arguments, code=0):
        """Runs --size in a virtual machine whose display tool adds no mode; install-edid.sh ends with code."""
        self.virtual_output = "Virtual-1"
        self.backend = Backend({"Virtual-1": [mode("1280x800@74.99", current=True)]})
        with mock.patch.object(cli.subprocess, "call", return_value=code) as call, mock.patch("os.geteuid", return_value=1000):
            result = self.run_cli(command_line_arguments)

        self.addCleanup(cli.edid_setup.remove_edids)
        return (*result, call)

    def test_new_size_in_a_virtual_machine_comes_at_boot(self):
        code, standard_output, error_output, call = self.run_boot_size(["--size", "2560x1440"])

        timing = cli.edid.parse_mode("2560x1440")
        self.assertEqual((code, error_output), (0, ""))
        self.assertEqual(
            standard_output,
            "A virtual machine takes a new size at boot: installing the virtual monitor with 2560x1440\n"
            "After the reboot, switch to it with: virtual-monitor --size 2560x1440\n",
        )
        command = call.call_args.args[0]
        self.assertEqual(command[:3], ["sudo", "bash", str(cli.edid_setup.INSTALL_SCRIPT)])
        self.assertEqual(command[-2:], ["Virtual-1", cli.edid_setup.boot_mode(timing)])
        self.assertEqual(Path(command[-3]).read_bytes(), cli.edid.generate(["2560x1440", *cli.edid.DEFAULT_MODES])[1])
        self.assertEqual(self.backend.applied, [])
        self.assertIsNone(choice.load())

    def test_new_size_in_a_virtual_machine_stops_when_the_install_fails(self):
        code, standard_output, error_output, call = self.run_boot_size(["--size", "2560x1440"], code=1)

        self.assertEqual((code, error_output), (1, ""))
        self.assertEqual(standard_output, "A virtual machine takes a new size at boot: installing the virtual monitor with 2560x1440\n")
        call.assert_called_once()

    def test_new_size_in_a_virtual_machine_needs_sudo_or_doas(self):
        self.tools = {}
        code, standard_output, error_output, call = self.run_boot_size(["--size", "2560x1440"])

        self.assertEqual((code, standard_output, error_output), (1, "", cli.NO_ELEVATION + "\n"))
        call.assert_not_called()

    def test_new_size_in_a_virtual_machine_whose_edid_cannot_be_written(self):
        with mock.patch("tempfile.mkdtemp", side_effect=OSError(30, "Read-only file system")):
            code, standard_output, error_output, call = self.run_boot_size(["--size", "2560x1440"])

        self.assertEqual((code, standard_output), (1, ""))
        self.assertEqual(error_output, "Cannot write the EDID file, so nothing changed: [Errno 30] Read-only file system\n")
        call.assert_not_called()

    def test_listed_size_in_a_virtual_machine_applies_it(self):
        code, standard_output, error_output, call = self.run_boot_size(["--size", "1280x800"])

        self.assertEqual((code, standard_output, error_output), (0, "applied 1280x800@74.99 on Virtual-1\n", ""))
        call.assert_not_called()

    def test_new_size_in_a_virtual_machine_with_the_virtual_monitor_is_added_through_xrandr(self):
        """Its driver takes no new EDID while it runs, even with the virtual monitor installed at boot."""
        self.virtual_output = "Virtual-1"
        self.backend = AddingBackend({"Virtual-1": [mode("1280x800@74.99", current=True)]})
        with mock.patch.object(displays, "command_line_connector", return_value="Virtual-1"):
            code, standard_output, error_output, call, _sleep = self.run_size(["--size", "3440x1440"])

        timing = cli.edid.parse_mode("3440x1440")
        self.assertEqual((code, error_output), (0, ""))
        self.assertTrue(standard_output.startswith("Adding 3440x1440 to Virtual-1\n"))
        self.assertEqual(self.backend.added, [("Virtual-1", timing)])
        call.assert_not_called()

    def test_new_size_without_the_virtual_monitor_is_added_through_xrandr(self):
        self.backend = AddingBackend({"Virtual-1": [mode("1280x800@74.99", current=True)]})
        self.tools = {}
        with mock.patch.object(displays, "command_line_connector", return_value=None):
            code, standard_output, error_output, call, _sleep = self.run_size(["--size", "3440x1440"])

        timing = cli.edid.parse_mode("3440x1440")
        added_id = f"3440x1440@{timing.refresh:.2f}"
        self.assertEqual((code, error_output), (0, ""))
        self.assertEqual(standard_output, f"Adding 3440x1440 to Virtual-1\napplied {added_id} on Virtual-1\n")
        self.assertEqual(self.backend.added, [("Virtual-1", timing)])
        self.assertEqual(self.backend.applied, [("Virtual-1", added_id)])
        self.assertEqual(choice.load()[:2], ("Virtual-1", added_id))
        call.assert_not_called()

    def test_new_size_with_the_virtual_monitor_gets_an_edid_also_through_xrandr(self):
        # The EDID stays at every boot, while a mode xrandr adds lasts until the X server ends
        self.backend = AddingBackend({"HDMI-1": [mode("2560x1080@59.98", current=True)]})
        code, standard_output, _error_output, call, _sleep = self.run_size(["--size", "2880x1800"])

        self.assertEqual(code, 0)
        self.assertTrue(standard_output.startswith("Giving the virtual monitor an EDID with 2880x1800\n"))
        self.assertEqual(self.backend.added, [])
        call.assert_called_once()

    def test_new_size_xrandr_does_not_list_fails(self):
        self.backend = AddingBackend({"Virtual-1": [mode("1280x800@74.99", current=True)]}, lists_added=False)
        with mock.patch.object(displays, "command_line_connector", return_value=None):
            code, standard_output, error_output, call, _sleep = self.run_size(["--size", "3440x1440"])

        self.assertEqual((code, standard_output), (1, "Adding 3440x1440 to Virtual-1\n"))
        self.assertEqual(error_output, "Virtual-1 does not list 3440x1440; see virtual-monitor --list\n")
        self.assertEqual(self.backend.applied, [])
        call.assert_not_called()

    def test_new_size_needs_the_virtual_monitors_output(self):
        """wlr-randr, KScreen and cosmic-randr leave out the virtual monitor's output while it is off: the
        new EDID would go to it while --size waited on the panel, the only output listed."""
        self.backend = Backend({"eDP-1": [mode("1920x1080@60.00", preferred=True, current=True)]})
        with mock.patch.object(cli.edid_setup, "write_edid") as write_edid:
            code, standard_output, error_output, call, sleep = self.run_size(["--size", "2880x1800"])

        self.assertEqual((code, standard_output), (1, ""))
        self.assertEqual(error_output, cli.edid_setup.NOT_VIRTUAL_OUTPUT.format(connector="eDP-1", size="2880x1800") + "\n")
        write_edid.assert_not_called()
        call.assert_not_called()
        sleep.assert_not_called()
        self.assertEqual(self.backend.applied, [])

    def test_size_listed_on_another_output_applies_it(self):
        self.backend = Backend({"eDP-1": [mode("1920x1080@60.00", preferred=True, current=True), mode("1280x720@60.00")]})
        code, standard_output, error_output, call, _sleep = self.run_size(["--size", "1280x720"])

        self.assertEqual((code, standard_output, error_output), (0, "applied 1280x720@60.00 on eDP-1\n", ""))
        self.assertEqual(self.backend.applied, [("eDP-1", "1280x720@60.00")])
        call.assert_not_called()

    def test_new_size_needs_sudo_or_doas_for_the_edid(self):
        self.tools = {}
        code, standard_output, error_output, call, _sleep = self.run_size(["--size", "2880x1800"])

        self.assertEqual((code, standard_output, error_output), (1, "", cli.NO_ELEVATION + "\n"))
        call.assert_not_called()

    def test_new_size_whose_edid_cannot_be_written(self):
        with mock.patch("tempfile.mkdtemp", side_effect=OSError(30, "Read-only file system")):
            code, standard_output, error_output, call, _sleep = self.run_size(["--size", "2880x1800"])

        self.assertEqual((code, standard_output), (1, ""))
        self.assertEqual(error_output, "Cannot write the EDID file, so nothing changed: [Errno 30] Read-only file system\n")
        call.assert_not_called()
        self.assertEqual(self.backend.applied, [])

    def test_new_size_gets_an_edid_and_applies_it(self):
        code, standard_output, error_output, call, sleep = self.run_size(["--size", "2880x1800"])

        self.assertEqual((code, error_output), (0, ""))
        self.assertEqual(standard_output, "Giving the virtual monitor an EDID with 2880x1800\napplied 2880x1800@56.30 on HDMI-1\n")
        command = call.call_args.args[0]
        self.assertEqual(command[:3], ["sudo", "bash", str(cli.edid_setup.SET_SCRIPT)])
        self.assertEqual(command[-1], "HDMI-A-1")
        self.assertEqual(Path(command[-2]).read_bytes(), cli.edid.generate(["2880x1800", *cli.edid.DEFAULT_MODES])[1])
        self.assertEqual(self.backend.applied, [("HDMI-1", "2880x1800@56.30")])
        self.assertEqual(choice.load()[:2], ("HDMI-1", "2880x1800@56.30"))
        sleep.assert_not_called()

    def test_size_with_a_clock_gets_an_edid_even_when_listed(self):
        self.backend.outputs()["HDMI-1"].append(mode("2880x1800@50.00"))
        code, _standard_output, _error_output, call, _sleep = self.run_size(["--size", "2880x1800@312"])

        self.assertEqual(code, 0)
        call.assert_called_once()
        self.assertEqual(self.backend.applied, [("HDMI-1", "2880x1800@56.30")])

    def test_new_size_stops_when_the_script_fails(self):
        code, _standard_output, error_output, call, sleep = self.run_size(["--size", "2880x1800"], code=1)

        self.assertEqual((code, error_output), (1, ""))
        call.assert_called_once()
        sleep.assert_not_called()
        self.assertEqual(self.backend.applied, [])

    def test_new_size_the_desktop_does_not_list(self):
        code, _standard_output, error_output, _call, sleep = self.run_size(["--size", "2880x1800"], lists_new_mode=False)

        self.assertEqual(code, 1)
        self.assertEqual(error_output, "The desktop does not list 2880x1800 yet; see virtual-monitor --list\n")
        self.assertEqual(sleep.call_count, cli.edid_setup.WAIT_ATTEMPTS - 1)
        self.assertEqual(self.backend.applied, [])

    def run_stale_size(self, text, *later):
        """Runs --size text where the desktop lists the old modes right after set-edid.sh ends, and after
        each wait the next modes of later, the last ones from then on; returns what run_cli does and the waits."""
        waits = []

        def wait(seconds):
            waits.append(seconds)
            self.backend._outputs["HDMI-1"] = later[min(len(waits), len(later)) - 1]

        with mock.patch.object(cli.subprocess, "call", return_value=0) as call, mock.patch.object(
            cli.edid_setup.time, "sleep", side_effect=wait
        ), mock.patch("os.geteuid", return_value=1000):
            result = self.run_cli(["--size", text])

        self.addCleanup(Path(call.call_args.args[0][-2]).parent.rmdir)
        self.addCleanup(Path(call.call_args.args[0][-2]).unlink)
        return (*result, waits)

    def test_new_size_waits_past_the_mode_of_that_size_listed_before(self):
        """--size 2560x1080:50 on an output that lists 2560x1080 at 59.98 Hz: until the desktop reads the
        new EDID it still lists the old mode, which Mutter or xrandr would refuse, and whose KScreen id may
        name another."""
        old = list(self.backend._outputs["HDMI-1"])
        new = [mode("2560x1080@49.99", preferred=True), mode("3440x1440@59.24"), mode("1920x1080@60.00")]
        code, standard_output, error_output, waits = self.run_stale_size("2560x1080:50", old, [], new)

        self.assertEqual((code, error_output), (0, ""))
        self.assertEqual(standard_output, "Giving the virtual monitor an EDID with 2560x1080:50\napplied 2560x1080@49.99 on HDMI-1\n")
        self.assertEqual(self.backend.applied, [("HDMI-1", "2560x1080@49.99")])
        self.assertEqual(waits, [0.5, 0.5, 0.5])

    def test_new_size_gives_up_when_only_the_old_rate_is_listed(self):
        code, standard_output, error_output, waits = self.run_stale_size("2560x1080:50", list(self.backend._outputs["HDMI-1"]))

        self.assertEqual((code, standard_output), (1, "Giving the virtual monitor an EDID with 2560x1080:50\n"))
        self.assertEqual(error_output, "The desktop does not list 2560x1080 yet; see virtual-monitor --list\n")
        self.assertEqual(waits, [0.5] * (cli.edid_setup.WAIT_ATTEMPTS - 1))
        self.assertEqual(self.backend.applied, [])

    def test_a_new_edid_with_the_same_modes_applies_at_the_last_check(self):
        """--size 2560x1080:60 gives the mode the output already lists: the listing stays as it was."""
        code, _standard_output, error_output, waits = self.run_stale_size("2560x1080:60", list(self.backend._outputs["HDMI-1"]))

        self.assertEqual((code, error_output), (0, ""))
        self.assertEqual(waits, [0.5] * (cli.edid_setup.WAIT_ATTEMPTS - 1))
        self.assertEqual(self.backend.applied, [("HDMI-1", "2560x1080@59.98")])

    def test_size_and_apply_go_alone(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            cli.parse_arguments(["--size", "2880x1800", "--apply", "1920x1080@60.00"])

    def test_apply_with_scale_saves_it_for_the_size(self):
        code, _standard_output, _error_output = self.run_cli(["--apply", "1920x1080@60.00", "--scale", "1.25"])

        self.assertEqual(code, 0)
        self.assertEqual(choice.size_settings(1920, 1080), {"scale": 1.25})
        self.assertEqual(self.backend.last_change, displays.ModeChange("HDMI-1", "1920x1080@60.00", 1.25))

    def test_scale_alone_rescales_the_current_mode(self):
        code, standard_output, _error_output = self.run_cli(["--scale", "2"])

        self.assertEqual((code, standard_output), (0, "applied 2560x1080@59.98 on HDMI-1\n"))
        self.assertEqual(self.backend.last_change.scale, 2.0)
        self.assertEqual(choice.size_settings(2560, 1080), {"scale": 2.0})

    def test_a_scale_the_display_refuses_keeps_the_old_one(self):
        # Mutter on X11 refuses logical monitors of different scales; kept, 2 would fail every later switch
        choice.save_setting(2560, 1080, "scale", 1.25)
        self.backend.error = displays.DisplayError("Logical monitor scales must be identical")
        code, standard_output, error_output = self.run_cli(["--scale", "2"])

        self.assertEqual((code, standard_output), (1, ""))
        self.assertEqual(error_output, "Failed: Logical monitor scales must be identical\n")
        self.assertEqual(choice.size_settings(2560, 1080), {"scale": 1.25})
        self.assertIsNone(choice.load())

    def test_next_with_scale_saves_it_for_the_next_mode(self):
        code, standard_output, _error_output = self.run_cli(["--next", "--scale", "1.5"])

        self.assertEqual((code, standard_output), (0, "applied 1920x1080@60.00 on HDMI-1\n"))
        self.assertEqual(self.backend.last_change, displays.ModeChange("HDMI-1", "1920x1080@60.00", 1.5))
        self.assertEqual(choice.size_settings(1920, 1080), {"scale": 1.5})

    def test_scale_with_an_option_that_switches_no_mode_is_refused(self):
        for options, conflict in (
            (["--list"], "--list"),
            (["--restore"], "--restore"),
            (["--install-edid"], "--install-edid"),
            (["--auto-login"], "--auto-login"),
            (["--auto-login", "off"], "--auto-login"),
        ):
            for scale in ("1.5", "auto"):
                with self.subTest(options=options, scale=scale):
                    error_output = io.StringIO()
                    with self.assertRaises(SystemExit) as raised, contextlib.redirect_stderr(error_output):
                        self.run_cli([*options, "--scale", scale])

                    self.assertEqual(raised.exception.code, 2)
                    self.assertTrue(error_output.getvalue().startswith("usage: virtual-monitor "))
                    self.assertTrue(
                        error_output.getvalue().endswith(f"virtual-monitor: error: argument --scale: not allowed with argument {conflict}\n")
                    )
                    self.assertEqual(self.backend.applied, [])
                    self.assertEqual(choice.load_settings(), {})

    def whole_scales(self):
        """A backend whose modes support only whole scales, as Mutter without fractional scaling (GNOME on X11)."""
        self.backend = Backend(
            {"HDMI-1": [mode("2360x1640@60.00", current=True, scales=(1.0, 2.0)), mode("1920x1080@60.00", scales=(1.0, 2.0))]}
        )

    def test_a_scale_the_mode_does_not_support_says_which_one_the_desktop_took(self):
        self.whole_scales()
        code, standard_output, error_output = self.run_cli(["--scale", "1.75"])

        self.assertEqual((code, error_output), (0, ""))
        self.assertEqual(
            standard_output,
            "applied 2360x1640@60.00 on HDMI-1\n"
            "The desktop has no scale 1.75 for 2360x1640, so it took 2, the closest one it has.\n",
        )
        self.assertEqual(choice.size_settings(2360, 1640), {"scale": 2.0})
        self.assertEqual(self.backend.last_change.scale, 2.0)

    def test_a_scale_another_monitor_does_not_support_takes_one_they_all_do_when_mutter_needs_one_scale(self):
        # GNOME on X11: every monitor takes the one scale, and the 1366x768 panel takes only 1
        panel = (("eDP-1", "LGD", "Panel", "0"), [("1366x768@60.00", 1366, 768, 60.0, 1.0, [1.0], {"is-current": True})], {})
        virtual = (("HDMI-1", "VHD", "Virtual", "0"), [("3840x2160@60.00", 3840, 2160, 60.0, 1.0, [1.0, 2.0], {"is-current": True})], {})
        self.backend = Backend(displays.mutter_outputs([panel, virtual], {"global-scale-required": True}))
        code, standard_output, _error_output = self.run_cli(["--scale", "2"])

        self.assertEqual(code, 0)
        self.assertEqual(
            standard_output,
            "applied 3840x2160@60.00 on HDMI-1\n"
            "The desktop has no scale 2 for 3840x2160, so it took 1, the closest one it has.\n",
        )
        self.assertEqual(choice.size_settings(3840, 2160), {"scale": 1.0})
        self.assertEqual(self.backend.last_change.scale, 1.0)

    def test_a_supported_scale_says_only_applied(self):
        self.whole_scales()
        code, standard_output, _error_output = self.run_cli(["--scale", "2"])

        self.assertEqual((code, standard_output), (0, "applied 2360x1640@60.00 on HDMI-1\n"))
        self.assertEqual(choice.size_settings(2360, 1640), {"scale": 2.0})

    def test_an_automatic_scale_the_mode_does_not_support_says_which_one_the_desktop_took(self):
        # The automatic scale of a tablet-like mode is 1.5, with --scale auto as without --scale
        self.whole_scales()
        for options in (["--apply", "2360x1640@60.00"], ["--scale", "auto"]):
            with self.subTest(options=options):
                code, standard_output, _error_output = self.run_cli(options)

                self.assertEqual(code, 0)
                self.assertEqual(
                    standard_output.splitlines(),
                    ["applied 2360x1640@60.00 on HDMI-1", "The desktop has no scale 1.5 for 2360x1640, so it took 1, the closest one it has."],
                )
                self.assertEqual(choice.size_settings(2360, 1640), {})

    def test_a_saved_scale_the_mode_does_not_support_says_which_one_the_desktop_took(self):
        # Saved by an older version, or in a session with fractional scaling
        choice.save_setting(1920, 1080, "scale", 1.25)
        self.whole_scales()
        code, standard_output, _error_output = self.run_cli(["--apply", "1920x1080@60.00"])

        self.assertEqual(code, 0)
        self.assertEqual(
            standard_output.splitlines()[1:],
            ["The desktop has no scale 1.25 for 1920x1080, so it took 1, the closest one it has."],
        )

    def test_scale_with_temp_does_not_remember_the_mode(self):
        self.run_cli(["--scale", "2", "--temp"])

        self.assertEqual(self.backend.last_change.scale, 2.0)
        self.assertIsNone(choice.load())

    def test_auto_scale_removes_the_saved_one(self):
        choice.save_setting(2560, 1080, "scale", 2.0)
        self.run_cli(["--scale", "auto"])

        self.assertEqual(choice.size_settings(2560, 1080), {})
        self.assertEqual(self.backend.last_change.scale, 1.0)

    def test_scale_without_current_mode_fails(self):
        code, _standard_output, error_output = self.run_cli(["--scale", "2"], backend=Backend({"HDMI-1": [mode("1920x1080@60.00")]}))

        self.assertEqual(code, 1)
        self.assertEqual(error_output, "Failed: the output has no current mode\n")

    def test_a_mode_the_output_does_not_list_is_refused(self):
        code, standard_output, error_output = self.run_cli(["--apply", "9x9@1", "--scale", "2"])

        self.assertEqual((code, standard_output), (1, ""))
        self.assertEqual(error_output, "HDMI-1 does not list the mode 9x9@1; see virtual-monitor --list\n")
        self.assertEqual(self.backend.applied, [])
        self.assertEqual(choice.load_settings(), {})
        self.assertIsNone(choice.load())

    def test_scale_argument(self):
        self.assertEqual(cli.scale_argument("1.5"), 1.5)
        self.assertEqual(cli.scale_argument("0.5"), 0.5)
        self.assertEqual(cli.scale_argument("4"), 4.0)
        self.assertEqual(cli.scale_argument("auto"), cli.AUTO_SCALE)
        for text, message in (
            ("big", "^not a number: big$"),
            ("0", "^use a scale from 0 to 4, or auto: 0$"),
            ("4.5", "^use a scale from 0 to 4, or auto: 4.5$"),
            ("-1", "^use a scale from 0 to 4, or auto: -1$"),
            ("nan", "^use a scale from 0 to 4, or auto: nan$"),
            ("inf", "^use a scale from 0 to 4, or auto: inf$"),
            ("-infinity", "^use a scale from 0 to 4, or auto: -infinity$"),
            ("1e999", "^use a scale from 0 to 4, or auto: 1e999$"),
        ):
            with self.subTest(text=text), self.assertRaisesRegex(cli.argparse.ArgumentTypeError, message):
                cli.scale_argument(text)

    def test_rotation_is_no_longer_an_option(self):
        with self.assertRaises(SystemExit) as raised, contextlib.redirect_stderr(io.StringIO()):
            cli.parse_arguments(["--rotation", "left"])

        self.assertEqual(raised.exception.code, 2)

    def test_version(self):
        standard_output = io.StringIO()
        with self.assertRaises(SystemExit) as raised, contextlib.redirect_stdout(standard_output):
            cli.parse_arguments(["--version"])

        self.assertEqual(raised.exception.code, 0)
        self.assertEqual(standard_output.getvalue(), f"virtual-monitor {__version__}\n")

    def test_options_are_exclusive(self):
        with self.assertRaises(SystemExit) as raised, contextlib.redirect_stderr(io.StringIO()):
            cli.parse_arguments(["--list", "--restore"])

        self.assertEqual(raised.exception.code, 2)

        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            cli.parse_arguments(["--next", "--apply", "m"])

    def test_temp_alone_lists(self):
        code, standard_output, _error_output = self.run_cli(["--temp"])

        self.assertEqual(code, 0)
        self.assertIn("session:", standard_output)
        self.assertEqual(self.backend.applied, [])

    def test_help(self):
        standard_output = io.StringIO()
        with self.assertRaises(SystemExit) as raised, contextlib.redirect_stdout(standard_output):
            cli.parse_arguments(["--help"])

        self.assertEqual(raised.exception.code, 0)
        self.assertIn("--apply ID", standard_output.getvalue())


if __name__ == "__main__":
    unittest.main()
