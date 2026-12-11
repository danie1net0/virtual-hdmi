import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from virtual_monitor import displays, edid, edid_setup

ROOT = Path(__file__).resolve().parent.parent


class DrmTestCase(unittest.TestCase):
    """A fake /sys/class/drm: card folders, outputs with a status file, and other entries."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.drm = Path(folder.name)
        (self.drm / "card1").mkdir()
        (self.drm / "version").write_text("drm 1.1.0\n")

    def output(self, name, status):
        folder = self.drm / name
        folder.mkdir()
        (folder / "status").write_text(f"{status}\n")


class OutputsTest(DrmTestCase):
    def test_connector_name(self):
        self.assertEqual(edid_setup.connector_name(Path("card1-HDMI-A-1")), "HDMI-A-1")
        self.assertEqual(edid_setup.connector_name(Path("card10-DP-3")), "DP-3")
        self.assertIsNone(edid_setup.connector_name(Path("card1")))
        self.assertIsNone(edid_setup.connector_name(Path("renderD128")))

    def test_external_outputs_skip_built_in_panels_and_other_entries(self):
        self.output("card1-HDMI-A-1", "connected")
        self.output("card1-DP-2", "disconnected")
        self.output("card0-eDP-1", "connected")
        self.output("card0-Writeback-1", "unknown")
        (self.drm / "card1-DP-3").mkdir()

        self.assertEqual(edid_setup.external_outputs(self.drm), [("DP-2", "disconnected"), ("HDMI-A-1", "connected")])

    def test_free_output_prefers_hdmi_then_dp_then_dvi(self):
        self.output("card1-DVI-D-1", "disconnected")
        self.output("card1-DP-1", "disconnected")
        self.output("card1-HDMI-A-2", "disconnected")
        self.output("card1-HDMI-A-1", "connected")
        self.output("card1-VGA-1", "disconnected")
        self.assertEqual(edid_setup.free_output(self.drm), "HDMI-A-2")

    def test_free_output_by_name_within_the_same_kind(self):
        self.output("card1-DP-3", "disconnected")
        self.output("card1-DP-1", "disconnected")
        self.assertEqual(edid_setup.free_output(self.drm), "DP-1")

    def test_free_output_of_other_kinds(self):
        self.output("card1-VGA-1", "disconnected")
        self.output("card1-DVI-I-1", "disconnected")
        self.assertEqual(edid_setup.free_output(self.drm), "DVI-I-1")
        self.assertEqual(edid_setup.preference("VGA-1"), (3, "VGA-1"))

    def test_built_in_panels_are_never_free(self):
        for name in ("card0-eDP-1", "card0-LVDS-1", "card0-DSI-1", "card0-DPI-1", "card0-Virtual-1", "card0-Writeback-1"):
            self.output(name, "disconnected")

        self.assertIsNone(edid_setup.free_output(self.drm))

    def test_dp_comes_before_dvi_and_dvi_before_the_rest(self):
        self.output("card1-DVI-D-1", "disconnected")
        self.output("card1-DP-1", "disconnected")
        self.assertEqual(edid_setup.free_output(self.drm), "DP-1")

        (self.drm / "card1-DP-1" / "status").write_text("connected\n")
        self.output("card1-Composite-1", "disconnected")
        self.assertEqual(edid_setup.free_output(self.drm), "DVI-D-1")

    def test_no_free_output(self):
        self.output("card1-HDMI-A-1", "connected")
        self.output("card0-eDP-1", "disconnected")
        self.assertIsNone(edid_setup.free_output(self.drm))

    def test_missing_drm_folder(self):
        self.assertEqual(edid_setup.external_outputs(self.drm / "missing"), [])
        self.assertIsNone(edid_setup.free_output(self.drm / "missing"))

    def test_target_is_the_output_of_this_boot(self):
        self.output("card1-DP-1", "disconnected")
        with mock.patch.object(displays, "command_line_connector", return_value="HDMI-A-1"):
            self.assertEqual(edid_setup.target_output(self.drm), "HDMI-A-1")

    def test_target_without_edid_at_boot_is_a_free_output(self):
        self.output("card1-DP-1", "disconnected")
        with mock.patch.object(displays, "command_line_connector", return_value=None):
            self.assertEqual(edid_setup.target_output(self.drm), "DP-1")

    def test_default_folder(self):
        self.assertEqual(edid_setup.DRM, Path("/sys/class/drm"))

    def test_outputs_include_built_in_and_virtual_ones(self):
        self.output("card1-HDMI-A-1", "connected")
        self.output("card0-Virtual-1", "connected")
        (self.drm / "card1-DP-1").mkdir()

        self.assertEqual(edid_setup.outputs(self.drm), [("Virtual-1", "connected"), ("HDMI-A-1", "connected")])
        self.assertEqual(edid_setup.outputs(self.drm / "missing"), [])

    def test_virtual_output_is_the_first_virtual_one(self):
        self.output("card0-Virtual-2", "connected")
        self.output("card0-Virtual-1", "connected")
        self.output("card1-HDMI-A-1", "disconnected")
        self.assertEqual(edid_setup.virtual_output(self.drm), "Virtual-1")

    def test_other_outputs_are_no_virtual_output(self):
        self.output("card1-HDMI-A-1", "disconnected")
        self.output("card1-eDP-1", "connected")
        (self.drm / "card0-Virtual-1").mkdir()  # no status: no output

        self.assertIsNone(edid_setup.virtual_output(self.drm))
        self.assertIsNone(edid_setup.virtual_output(self.drm / "missing"))

    def test_target_without_a_free_output_is_the_virtual_machines(self):
        self.output("card1-HDMI-A-1", "connected")
        self.output("card0-Virtual-1", "connected")
        with mock.patch.object(displays, "command_line_connector", return_value=None):
            self.assertEqual(edid_setup.target_output(self.drm), "Virtual-1")

    def test_target_prefers_a_free_output_to_the_virtual_machines(self):
        self.output("card1-HDMI-A-1", "disconnected")
        self.output("card0-Virtual-1", "connected")
        with mock.patch.object(displays, "command_line_connector", return_value=None):
            self.assertEqual(edid_setup.target_output(self.drm), "HDMI-A-1")

    def test_no_target(self):
        self.output("card1-HDMI-A-1", "connected")
        with mock.patch.object(displays, "command_line_connector", return_value=None):
            self.assertIsNone(edid_setup.target_output(self.drm))


class CurrentTimingsTest(DrmTestCase):
    def edid(self, name, data):
        self.output(name, "connected")
        (self.drm / name / "edid").write_bytes(data)

    def test_reads_the_modes_the_virtual_monitor_has_now(self):
        timings, data = edid.generate(["2880x1800", *edid.DEFAULT_MODES])
        self.edid("card1-HDMI-A-1", data)
        self.edid("card1-HDMI-A-2", edid.generate(["1920x1080"])[1])

        self.assertEqual(edid_setup.current_timings("HDMI-A-1", self.drm), timings)

    def test_takes_the_output_whose_edid_is_ours(self):
        timings, data = edid.generate(["2880x1800"])
        self.edid("card0-HDMI-A-1", bytes(256))
        self.edid("card1-HDMI-A-1", data)

        self.assertEqual(edid_setup.current_timings("HDMI-A-1", self.drm), timings)

    def test_no_modes_from_another_edid(self):
        ours = edid.generate(["2880x1800"])[1]
        others = (ours[:8] + b"\x59\x05" + ours[10:], ours[:128], ours + bytes(128), b"")
        for data in others:
            with self.subTest(size=len(data)):
                self.edid("card1-HDMI-A-1", data)
                self.assertEqual(edid_setup.current_timings("HDMI-A-1", self.drm), [])
                (self.drm / "card1-HDMI-A-1" / "edid").unlink()
                (self.drm / "card1-HDMI-A-1" / "status").unlink()
                (self.drm / "card1-HDMI-A-1").rmdir()

    def test_no_modes_without_an_edid_file_or_output(self):
        self.output("card1-HDMI-A-1", "connected")

        self.assertEqual(edid_setup.read_edid(self.drm / "card1-HDMI-A-1"), b"")
        self.assertEqual(edid_setup.current_timings("HDMI-A-1", self.drm), [])
        self.assertEqual(edid_setup.current_timings("HDMI-A-1", self.drm / "missing"), [])


class InstallTest(unittest.TestCase):
    def test_write_edid_generates_the_modes(self):
        path = edid_setup.write_edid(["1920x1080@148.5"])
        self.addCleanup(edid_setup.remove_edids)

        self.assertEqual(path.name, "virtual-monitor.bin")
        self.assertTrue(path.parent.name.startswith("edid-"))
        self.assertEqual(path.read_bytes(), edid.generate(["1920x1080@148.5"])[1])

    def test_write_edid_refuses_invalid_modes(self):
        with mock.patch("tempfile.mkdtemp") as make_folder, self.assertRaises(edid.EdidError):
            edid_setup.write_edid(["nope"])

        make_folder.assert_not_called()
        self.assertEqual(edid_setup.EDID_FOLDERS, [])

    def test_remove_edids_removes_every_file_written_and_its_folder(self):
        paths = [edid_setup.write_edid(["1920x1080@148.5"]), edid_setup.write_edid(["2880x1800"])]
        self.addCleanup(edid_setup.remove_edids)
        self.assertEqual(edid_setup.EDID_FOLDERS, [path.parent for path in paths])

        edid_setup.remove_edids()

        self.assertEqual([path.parent.exists() for path in paths], [False, False])
        self.assertEqual(edid_setup.EDID_FOLDERS, [])

    def test_remove_edids_skips_a_folder_already_gone(self):
        first, second = edid_setup.write_edid(["1920x1080@148.5"]), edid_setup.write_edid(["2880x1800"])
        self.addCleanup(edid_setup.remove_edids)
        first.unlink()
        first.parent.rmdir()

        edid_setup.remove_edids()

        self.assertFalse(second.parent.exists())
        self.assertEqual(edid_setup.EDID_FOLDERS, [])

    def test_the_terminal_leaves_no_edid_file_behind(self):
        # The terminal runs the script and exits: the file goes at exit
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        code = "from virtual_monitor import edid_setup; print(edid_setup.write_edid(['1920x1080@148.5']))"
        environment = {**os.environ, "TMPDIR": folder.name}
        printed = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=environment, capture_output=True, text=True, check=True)

        written = Path(printed.stdout.strip())
        self.assertEqual(written.parent.parent, Path(folder.name))
        self.assertEqual(list(Path(folder.name).iterdir()), [])

    def test_install_command(self):
        script = str(ROOT / "scripts" / "install-edid.sh")
        self.assertEqual(edid_setup.install_command(Path("/tmp/edid.bin"), "DP-1", ["sudo"]), ["sudo", "bash", script, "/tmp/edid.bin", "DP-1"])
        self.assertEqual(edid_setup.install_command(Path("/tmp/edid.bin"), "DP-1", []), ["bash", script, "/tmp/edid.bin", "DP-1"])

    def test_install_command_gives_a_virtual_output_the_first_mode(self):
        path = edid_setup.write_edid(["2560x1440:75", "1920x1080"])
        self.addCleanup(edid_setup.remove_edids)
        script = str(ROOT / "scripts" / "install-edid.sh")

        command = edid_setup.install_command(path, "Virtual-1", ["pkexec"])

        self.assertEqual(command, ["pkexec", "bash", script, str(path), "Virtual-1", "2560x1440@75"])

    def test_boot_mode_rounds_the_rate_to_whole_hertz(self):
        self.assertEqual(edid_setup.boot_mode(edid.Timing(2560, 1440, 241500, 2720, 1481)), "2560x1440@60")
        self.assertEqual(edid_setup.boot_mode(edid.Timing(1920, 1080, 148350, 2200, 1125)), "1920x1080@60")
        self.assertEqual(edid_setup.boot_mode(edid.Timing(1920, 1080, 145000, 2200, 1125)), "1920x1080@59")

    def test_install_script_ships_with_the_app(self):
        self.assertTrue(edid_setup.INSTALL_SCRIPT.is_file())


def listed(width, height, refresh):
    return displays.Mode(f"{width}x{height}@{refresh}", width, height, refresh, False, False)


class ModesBackend(displays.Backend):
    """Lists the modes of each call in turn, the last one from then on; an exception is raised."""

    name = "Fake (test)"

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = 0

    def outputs(self):
        answer = self.answers[min(self.calls, len(self.answers) - 1)]
        self.calls += 1
        if isinstance(answer, Exception):
            raise answer

        return {"HDMI-1": answer}

    def apply(self, change):
        raise AssertionError("not used")


class OutputsBackend(displays.Backend):
    """Lists outputs, each with its modes, and the ones with the virtual monitor's EDID."""

    name = "Fake (test)"

    def __init__(self, outputs, virtual=()):
        self.listed = outputs
        self.virtual = list(virtual)

    def outputs(self):
        return self.listed

    def edid_connectors(self):
        return self.virtual

    def apply(self, change):
        raise AssertionError("not used")


def timings(*modes):
    return [edid.parse_mode(mode) for mode in modes]


class CustomSizeTest(unittest.TestCase):
    def test_custom_timings_put_the_size_first_then_the_defaults(self):
        self.assertEqual(edid_setup.custom_timings(edid.parse_mode("2880x1800"), []), timings("2880x1800", *edid.DEFAULT_MODES))

    def test_custom_timings_drop_the_default_of_the_same_size(self):
        self.assertEqual(
            edid_setup.custom_timings(edid.parse_mode("3440x1440@330"), []),
            timings("3440x1440@330", "2560x1080@216", "3008x1260@241.5", "2360x1640@297"),
        )

    def test_custom_timings_keep_a_mode_of_the_same_width_only(self):
        for text in ("3440x1441", "3441x1440"):
            with self.subTest(text=text):
                self.assertIn(edid.parse_mode("3440x1440@312"), edid_setup.custom_timings(edid.parse_mode(text), []))

    def test_custom_timings_keep_the_modes_the_virtual_monitor_has_now(self):
        """A size asked for before stays, so going back to it needs no new EDID."""
        current = timings("2880x1800", *edid.DEFAULT_MODES)

        self.assertEqual(
            edid_setup.custom_timings(edid.parse_mode("1920x1200"), current),
            timings("1920x1200", "2880x1800", *edid.DEFAULT_MODES),
        )

    def test_custom_timings_replace_the_current_mode_of_the_same_size(self):
        current = timings("2880x1800", "1920x1200", *edid.DEFAULT_MODES)

        self.assertEqual(
            edid_setup.custom_timings(edid.parse_mode("1920x1200:50"), current),
            timings("1920x1200:50", "2880x1800", *edid.DEFAULT_MODES),
        )

    def test_custom_timings_drop_the_last_modes_beyond_what_an_edid_holds(self):
        current = timings(*[f"{1000 + position}x700" for position in range(edid.MAXIMUM_MODES)])

        modes = edid_setup.custom_timings(edid.parse_mode("2880x1800"), current)

        self.assertEqual(modes, [edid.parse_mode("2880x1800"), *current[: edid.MAXIMUM_MODES - 1]])
        self.assertEqual(len(edid.build_edid(modes, edid.DEFAULT_VICS)), 256)

    def test_size_mode_takes_the_rate_closest_to_the_timing(self):
        timing = edid.parse_mode("2880x1800")  # 56.3 Hz
        modes = [listed(2880, 1800, 60.0), listed(2880, 1800, 56.0), listed(2880, 1800, 50.0), listed(1920, 1080, 56.3)]
        self.assertEqual(edid_setup.size_mode(modes, timing), modes[1])
        self.assertEqual(edid_setup.size_mode(list(reversed(modes)), timing), modes[1])

    def test_size_mode_needs_width_and_height(self):
        timing = edid.parse_mode("2880x1800")
        self.assertIsNone(edid_setup.size_mode([listed(2880, 1864, 56.3), listed(2560, 1800, 56.3)], timing))
        self.assertIsNone(edid_setup.size_mode([], timing))

    def listed_mode(self, modes, text):
        return edid_setup.listed_mode(modes, text, edid.parse_mode(text))

    def test_listed_mode_of_a_plain_size(self):
        modes = [listed(1920, 1080, 60.0), listed(2880, 1800, 56.3)]
        self.assertEqual(self.listed_mode(modes, "2880x1800"), modes[1])
        self.assertIsNone(self.listed_mode(modes, "2560x1600"))

    def test_listed_mode_with_a_clock_or_rate_needs_a_new_edid(self):
        modes = [listed(2880, 1800, 56.3)]
        self.assertIsNone(self.listed_mode(modes, "2880x1800@330"))
        self.assertIsNone(self.listed_mode(modes, "2880x1800:50"))

    def test_listed_modes_while_the_output_is_away(self):
        self.assertEqual(edid_setup.listed_modes(ModesBackend(displays.DisplayError("gone")), "HDMI-1"), [])
        self.assertEqual(edid_setup.listed_modes(ModesBackend([listed(1920, 1080, 60.0)]), "HDMI-1"), [listed(1920, 1080, 60.0)])

    def test_listed_modes_let_other_errors_through(self):
        with self.assertRaises(RuntimeError):
            edid_setup.listed_modes(ModesBackend(RuntimeError("bug")), "HDMI-1")

    def test_listing_tells_modes_apart_by_id_size_and_rate_in_order(self):
        modes = [displays.Mode("1", 1920, 1080, 60.0, True, True), displays.Mode("2", 2560, 1080, 50.0, False, False, (1.0, 2.0))]
        self.assertEqual(edid_setup.listing(modes), [("1", 1920, 1080, 60.0), ("2", 2560, 1080, 50.0)])

    def test_listing_leaves_out_which_mode_is_current(self):
        before = [displays.Mode("1", 1920, 1080, 60.0, True, True), displays.Mode("2", 2560, 1080, 50.0, False, False)]
        after = [displays.Mode("1", 1920, 1080, 60.0, False, True), displays.Mode("2", 2560, 1080, 50.0, True, False)]
        self.assertEqual(edid_setup.listing(before), edid_setup.listing(after))

    def test_same_rate_takes_the_rounding_of_the_display_tools(self):
        timing = types.SimpleNamespace(width=2560, height=1080, refresh=50.0)
        for refresh, expected in ((50.0, True), (50.25, True), (49.75, True), (50.5, False), (49.5, False), (60.0, False)):
            with self.subTest(refresh=refresh):
                self.assertIs(edid_setup.same_rate(listed(2560, 1080, refresh), timing), expected)

    def test_new_size_mode_waits_for_the_listing_to_change(self):
        """Until the desktop reads the new EDID it lists the old modes, whose mode of the size may have another rate."""
        timing = edid.parse_mode("2560x1080:50")
        old = [listed(1920, 1080, 60.0), listed(2560, 1080, 60.0)]
        new = [listed(2560, 1080, 49.99), listed(1920, 1080, 60.0)]
        before = edid_setup.listing(old)

        self.assertIsNone(edid_setup.new_size_mode(old, timing, before, False))
        self.assertIsNone(edid_setup.new_size_mode(old, timing, before, True))
        self.assertIsNone(edid_setup.new_size_mode([], timing, before, False))
        self.assertEqual(edid_setup.new_size_mode(new, timing, before, False), new[0])
        self.assertEqual(edid_setup.new_size_mode(new, timing, before, True), new[0])

    def test_new_size_mode_takes_the_same_modes_at_the_last_check(self):
        """A new EDID with the same modes as the old one leaves the listing as it was."""
        timing = edid.parse_mode("2560x1080:50")
        modes = [listed(2560, 1080, 49.99), listed(1920, 1080, 60.0)]
        before = edid_setup.listing(modes)

        self.assertIsNone(edid_setup.new_size_mode(modes, timing, before, False))
        self.assertEqual(edid_setup.new_size_mode(modes, timing, before, True), modes[0])

    def test_new_size_mode_needs_the_rate_of_the_timing(self):
        timing = edid.parse_mode("2560x1080:50")
        modes = [listed(2560, 1080, 60.0)]

        self.assertIsNone(edid_setup.new_size_mode(modes, timing, [], False))
        self.assertIsNone(edid_setup.new_size_mode(modes, timing, [], True))

    def test_wait_for_size_checks_until_the_desktop_lists_it(self):
        wanted = listed(2880, 1800, 56.3)
        backend = ModesBackend([listed(1920, 1080, 60.0)], displays.DisplayError("gone"), [listed(1920, 1080, 60.0), wanted])
        with mock.patch.object(edid_setup.time, "sleep") as sleep:
            found = edid_setup.wait_for_size(backend, "HDMI-1", edid.parse_mode("2880x1800"), edid_setup.listing([listed(1920, 1080, 60.0)]))

        self.assertEqual(found, wanted)
        self.assertEqual(sleep.call_args_list, [mock.call(0.5), mock.call(0.5)])

    def test_wait_for_size_ignores_the_mode_of_the_size_listed_before(self):
        """--size 2560x1080:50 on an output that lists 2560x1080 at 60 Hz: the old mode is not the new one."""
        old = [listed(2560, 1080, 60.0), listed(1920, 1080, 60.0)]
        wanted = listed(2560, 1080, 49.99)
        backend = ModesBackend(old, old, displays.DisplayError("gone"), [wanted, listed(1920, 1080, 60.0)])
        with mock.patch.object(edid_setup.time, "sleep") as sleep:
            found = edid_setup.wait_for_size(backend, "HDMI-1", edid.parse_mode("2560x1080:50"), edid_setup.listing(old))

        self.assertEqual(found, wanted)
        self.assertEqual(backend.calls, 4)
        self.assertEqual(sleep.call_count, 3)

    def test_wait_for_size_takes_the_same_modes_only_at_the_last_check(self):
        modes = [listed(2560, 1080, 49.99), listed(1920, 1080, 60.0)]
        backend = ModesBackend(modes)
        with mock.patch.object(edid_setup.time, "sleep") as sleep:
            found = edid_setup.wait_for_size(backend, "HDMI-1", edid.parse_mode("2560x1080:50"), edid_setup.listing(modes))

        self.assertEqual(found, modes[0])
        self.assertEqual(backend.calls, 20)
        self.assertEqual(sleep.call_count, 19)

    def test_wait_for_size_gives_up(self):
        old = [listed(2560, 1080, 60.0)]
        backend = ModesBackend(old)
        with mock.patch.object(edid_setup.time, "sleep") as sleep:
            found = edid_setup.wait_for_size(backend, "HDMI-1", edid.parse_mode("2560x1080:50"), edid_setup.listing(old))

        self.assertIsNone(found)
        self.assertEqual(backend.calls, 20)
        self.assertEqual(sleep.call_args_list, [mock.call(0.5)] * 19)

    def test_wait_for_size_does_not_sleep_when_listed_at_once(self):
        wanted = listed(2880, 1800, 56.3)
        with mock.patch.object(edid_setup.time, "sleep") as sleep:
            found = edid_setup.wait_for_size(ModesBackend([wanted]), "HDMI-1", edid.parse_mode("2880x1800"), [])

        self.assertEqual(found, wanted)
        sleep.assert_not_called()

    def test_wait_finds_the_size_at_the_last_check(self):
        wanted = listed(2880, 1800, 56.3)
        backend = ModesBackend(*([[]] * 19), [wanted])
        with mock.patch.object(edid_setup.time, "sleep") as sleep:
            found = edid_setup.wait_for_size(backend, "HDMI-1", edid.parse_mode("2880x1800"), [])

        self.assertEqual(found, wanted)
        self.assertEqual(sleep.call_count, 19)

    def test_set_command(self):
        script = str(ROOT / "scripts" / "set-edid.sh")
        self.assertEqual(edid_setup.set_command(Path("/tmp/edid.bin"), "HDMI-A-1", ["pkexec"]), ["pkexec", "bash", script, "/tmp/edid.bin", "HDMI-A-1"])
        self.assertEqual(edid_setup.set_command(Path("/tmp/edid.bin"), "HDMI-A-1", []), ["bash", script, "/tmp/edid.bin", "HDMI-A-1"])

    def test_size_command_writes_the_edid_for_the_virtual_monitor(self):
        timing = edid.parse_mode("2880x1800")
        current = timings("1920x1200", *edid.DEFAULT_MODES)
        with mock.patch.object(displays, "command_line_connector", return_value="HDMI-A-1"), mock.patch.object(
            edid_setup, "current_timings", return_value=current
        ) as current_timings:
            command = edid_setup.size_command(timing, ["sudo"])

        written = Path(command[-2])
        self.addCleanup(edid_setup.remove_edids)
        self.assertEqual(command, ["sudo", "bash", str(edid_setup.SET_SCRIPT), str(written), "HDMI-A-1"])
        self.assertEqual(written.read_bytes(), edid.generate(["2880x1800", "1920x1200", *edid.DEFAULT_MODES])[1])
        current_timings.assert_called_once_with("HDMI-A-1")

    def test_a_new_size_needs_the_virtual_monitor(self):
        with mock.patch.object(displays, "command_line_connector", return_value=None), mock.patch.object(
            displays, "virtual_connectors", side_effect=AssertionError("not asked")
        ):
            self.assertEqual(edid_setup.size_refusal(OutputsBackend({"HDMI-1": []}), "HDMI-1", "2880x1800"), edid_setup.NOT_INSTALLED)

    def test_a_new_size_goes_to_the_virtual_monitors_output(self):
        with mock.patch.object(displays, "command_line_connector", return_value="HDMI-A-1"):
            self.assertEqual(edid_setup.size_refusal(OutputsBackend({"eDP-1": [], "HDMI-1": []}), "HDMI-1", "2880x1800"), "")

    def test_a_new_size_goes_to_the_virtual_monitors_output_named_by_an_x11_driver(self):
        """amdgpu's X11 driver names the kernel's HDMI-A-1 HDMI-A-0; its EDID tells it."""
        backend = OutputsBackend({"eDP": [], "HDMI-A-0": []}, ["HDMI-A-0"])
        with mock.patch.object(displays, "command_line_connector", return_value="HDMI-A-1"):
            self.assertEqual(edid_setup.size_refusal(backend, "HDMI-A-0", "2880x1800"), "")

    def test_a_new_size_does_not_go_to_another_output(self):
        """wlr-randr, KScreen and cosmic-randr leave out the virtual monitor's output while it is off,
        and pick_connector takes the panel: the new EDID would not reach it."""
        with mock.patch.object(displays, "command_line_connector", return_value="HDMI-A-1"):
            refusal = edid_setup.size_refusal(OutputsBackend({"eDP-1": []}), "eDP-1", "2880x1800")

        self.assertEqual(
            refusal,
            "eDP-1 does not list 2880x1800, and a new size goes only to the virtual monitor's output, which the "
            "desktop does not list now, as when it is off: turn it on in the display settings first",
        )

    def test_set_script_ships_with_the_app(self):
        self.assertTrue(edid_setup.SET_SCRIPT.is_file())


if __name__ == "__main__":
    unittest.main()


class AddingBackend(ModesBackend):
    """A ModesBackend whose display tool adds modes: add_mode moves on to the next answer."""

    adds_modes = True

    def add_mode(self, connector, timing):
        self.added = (connector, timing)
        self.calls += 1


class AddSizeTest(unittest.TestCase):
    def test_adds_the_size_and_returns_its_mode(self):
        timing = edid.parse_mode("3440x1440")
        backend = AddingBackend([listed(1920, 1080, 60.0)], [listed(1920, 1080, 60.0), listed(3440, 1440, 59.97)])

        self.assertEqual(edid_setup.add_size(backend, "HDMI-1", timing), listed(3440, 1440, 59.97))
        self.assertEqual(backend.added, ("HDMI-1", timing))

    def test_none_when_the_output_still_does_not_list_it(self):
        backend = AddingBackend([listed(1920, 1080, 60.0)])

        self.assertIsNone(edid_setup.add_size(backend, "HDMI-1", edid.parse_mode("3440x1440")))


class AtBootTest(unittest.TestCase):
    def test_a_virtual_machine_takes_a_new_size_at_boot(self):
        with mock.patch.object(edid_setup, "virtual_output", return_value="Virtual-1"):
            self.assertTrue(edid_setup.at_boot(OutputsBackend({})))
            self.assertFalse(edid_setup.at_boot(AddingBackend([])))

    def test_other_machines_take_it_now(self):
        with mock.patch.object(edid_setup, "virtual_output", return_value=None):
            self.assertFalse(edid_setup.at_boot(OutputsBackend({})))
            self.assertFalse(edid_setup.at_boot(AddingBackend([])))

    def test_boot_size_command_installs_the_size_on_the_virtual_output(self):
        timing = edid.parse_mode("2560x1440")
        current = timings("1920x1200", *edid.DEFAULT_MODES)
        with mock.patch.object(edid_setup, "virtual_output", return_value="Virtual-1"), mock.patch.object(
            edid_setup, "current_timings", return_value=current
        ) as current_timings:
            command = edid_setup.boot_size_command(timing, ["sudo"])

        written = Path(command[-3])
        self.addCleanup(edid_setup.remove_edids)
        script = str(edid_setup.INSTALL_SCRIPT)
        self.assertEqual(command, ["sudo", "bash", script, str(written), "Virtual-1", edid_setup.boot_mode(timing)])
        self.assertEqual(written.read_bytes(), edid.generate(["2560x1440", "1920x1200", *edid.DEFAULT_MODES])[1])
        current_timings.assert_called_once_with("Virtual-1")
