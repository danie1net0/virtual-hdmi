import dataclasses
import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from virtual_monitor import displays, edid
from tests import fake_gi

ROOT = Path(__file__).resolve().parent.parent
XRANDR = """Screen 0: minimum 320 x 200, current 3440 x 1440, maximum 16384 x 16384
   640x480       60.00
HDMI-1 connected primary 3440x1440+0+0 (normal left inverted right x axis y axis) 800mm x 335mm
   3440x1440     59.24*+
   2560x1080     59.98
   1920x1080     60.00 +  59.94
   1920x1080i    30.00
  h: width  3440 start 3488 end 3520 total 3600 skew    0 clock  88.67KHz
   1280x720      60.00 *
HDMI-2 disconnected (normal left inverted right x axis y axis)
   1024x768      60.00
DP-1 connected 1920x1080+3440+0 (normal) 530mm x 300mm
   1920x1080     60.00*+
"""

# What xrandr prints with amdgpu's X11 driver, whose names count from 0 (the kernel's HDMI-A-1 is
# its HDMI-A-0): a real monitor on DisplayPort-0, the virtual monitor's EDID on HDMI-A-0
XRANDR_AMDGPU = """Screen 0: minimum 320 x 200, current 5360 x 1440, maximum 16384 x 16384
DisplayPort-0 connected primary 1920x1080+3440+0 (normal left inverted right x axis y axis) 527mm x 296mm
   1920x1080     60.00*+  50.00    59.94
HDMI-A-0 connected 3440x1440+0+0 (normal left inverted right x axis y axis) 800mm x 335mm
   3440x1440     60.00*+
   2560x1080     60.00
HDMI-A-1 disconnected (normal left inverted right x axis y axis)
"""

# The same outputs in `xrandr --verbose`: properties and the EDID under each output, in hex lines of 16 bytes
XRANDR_AMDGPU_VERBOSE = """Screen 0: minimum 320 x 200, current 5360 x 1440, maximum 16384 x 16384
DisplayPort-0 connected primary 1920x1080+3440+0 (0x55) normal (normal left inverted right x axis y axis) 527mm x 296mm
\tIdentifier: 0x52
\tTimestamp:  27416
\tSubpixel:   unknown
\tGamma:      1.0:1.0:1.0
\tBrightness: 1.0
\tClones:    
\tCRTC:       1
\tCRTCs:      0 1 2 3
\tTransform:  1.000000 0.000000 0.000000
\t            0.000000 1.000000 0.000000
\t            0.000000 0.000000 1.000000
\t           filter: 
\tEDID: 
\t\t00ffffffffffff0010acb5a04c4b4b30
\t\t1a1c0104a5351e783ae245a8554da326
\t\t0b5054a54b00714f8180a9c0d1c00101
\t\t010101010101023a801871382d40582c
\t\t45000f282100001e000000ff00434656
\t\t394e38384a304b4b4c0a000000fc0044
\t\t454c4c205032343139480a20000000fd
\t\t00384c1e5311000a20202020202000c6
\tGAMMA_LUT_SIZE: 4096 
\t\trange: (0, -1)
\tTearFree: auto 
\t\tsupported: off, on, auto
\tmax bpc: 8 
\t\trange: (8, 16)
\tlink-status: Good 
\t\tsupported: Good, Bad
\tCONNECTOR_ID: 89 
\t\tsupported: 89
\tnon-desktop: 0 
\t\trange: (0, 1)
  1920x1080 (0x55) 148.500MHz +HSync +VSync *current +preferred
        h: width  1920 start 2008 end 2052 total 2200 skew    0 clock  67.50KHz
        v: height 1080 start 1084 end 1089 total 1125           clock  60.00Hz
HDMI-A-0 connected 3440x1440+0+0 (0x5a) normal (normal left inverted right x axis y axis) 800mm x 335mm
\tIdentifier: 0x53
\tTimestamp:  27416
\tSubpixel:   unknown
\tGamma:      1.0:1.0:1.0
\tBrightness: 1.0
\tClones:    
\tCRTC:       0
\tCRTCs:      0 1 2 3
\tTransform:  1.000000 0.000000 0.000000
\t            0.000000 1.000000 0.000000
\t            0.000000 0.000000 1.000000
\t           filter: 
\tEDID: 
\t\t00ffffffffffff005904010000000000
\t\t012201038050217806ee91a3544c9926
\t\t0f505400000001010101010101010101
\t\t010101010101e07970a0d0a017503020
\t\t3a00204f3100001e605400a0a038f440
\t\t30203a00204f3100001e565ec0a0b0ec
\t\t174030203a00204f3100001e000000fc
\t\t005669727475616c2055570a20200155
\t\t02030f0042100467030c001000003f04
\t\t7438a09068446130203a00204f310000
\t\t1e000000000000000000000000000000
\t\t00000000000000000000000000000000
\t\t00000000000000000000000000000000
\t\t00000000000000000000000000000000
\t\t00000000000000000000000000000000
\t\t0000000000000000000000000000009c
\tGAMMA_LUT_SIZE: 4096 
\t\trange: (0, -1)
\tlink-status: Good 
\t\tsupported: Good, Bad
\tCONNECTOR_ID: 92 
\t\tsupported: 92
  3440x1440 (0x5a) 312.000MHz +HSync +VSync *current +preferred
        h: width  3440 start 3488 end 3520 total 3600 skew    0 clock  86.67KHz
        v: height 1440 start 1443 end 1453 total 1463           clock  59.24Hz
  2560x1080 (0x5b) 216.000MHz +HSync +VSync
        h: width  2560 start 2608 end 2640 total 2720 skew    0 clock  79.41KHz
        v: height 1080 start 1083 end 1093 total 1324           clock  59.98Hz
HDMI-A-1 disconnected (normal left inverted right x axis y axis)
\tIdentifier: 0x54
\tTimestamp:  27416
\tSubpixel:   unknown
\tClones:    
\tCRTCs:      0 1 2 3
\tTransform:  1.000000 0.000000 0.000000
\t            0.000000 1.000000 0.000000
\t            0.000000 0.000000 1.000000
\t           filter: 
\tlink-status: Good 
\t\tsupported: Good, Bad
\tCONNECTOR_ID: 95 
\t\tsupported: 95
"""

# What wlr-randr prints, the same from 0.2 (Debian 12) to 0.5; --json only came in 0.4
WLR = """HDMI-A-1 "Dell Inc. DELL U3415W (HDMI-A-1)"
  Make: Dell Inc.
  Physical size: 800x330 mm
  Enabled: yes
  Modes:
    3440x1440 px, 59.239000 Hz (preferred, current)
    1920x1080 px, 60.000000 Hz
    1280x720 px, 50.000000 Hz (current)
    1024x768 px, 75.000000 Hz (preferred)
  Position: 0,0
  Scale: 1.000000
eDP-1 ""
  Enabled: no
  Modes:
    1920x1200 px, 60.000000 Hz (preferred)
HEADLESS-1 "Headless output 1"
  Modes:
    1280x720 px (current)
"""

KSCREEN = json.dumps(
    {
        "outputs": [
            {
                "name": "HDMI-A-1",
                "connected": True,
                "enabled": True,
                "currentModeId": "2",
                "preferredModes": ["1"],
                "modes": [
                    {"id": "1", "size": {"width": 3440, "height": 1440}, "refreshRate": 59.239},
                    {"id": 2, "size": {"width": 1920, "height": 1080}, "refreshRate": 60.0},
                ],
            },
            {"name": "HDMI-A-2", "connected": False, "modes": []},
            # Off: a mode set on it would not turn it on
            {
                "name": "eDP-1",
                "connected": True,
                "enabled": False,
                "modes": [{"id": "1", "size": {"width": 1920, "height": 1200}, "refreshRate": 60.0}],
            },
            {"name": "DP-1", "connected": True, "preferredModes": []},
        ]
    }
)


COSMIC = """output "HDMI-A-1" enabled=#true {
  description make="Linux Foundation" model="Virtual UW"
  physical 800 335
  position 0 0
  scale 1.00
  transform "normal"
  modes {
    mode 3440 1440 59240 preferred=#true
    mode 2360 1640 60010 current=#true
    mode 1920 1080 60000
  }
}
output "DP-1" enabled=#false {
  description model="Other"
  modes {
    mode 1920 1080 60000 current=#true
  }
}
output "DP-2" enabled=#true {
  description model="Second"
  modes {
    mode 2560 1440 143912 current=#true preferred=#true
  }
}
"""


def mutter_monitor(connector, *modes):
    """Monitor in the GetCurrentState format; each mode is (id, current, preferred)."""
    return (
        (connector, "VHD", "Virtual", "0"),
        [(mode_id, 1920, 1080, 60.0, 1.0, [1.0], {"is-current": current, "is-preferred": preferred}) for mode_id, current, preferred in modes],
        {},
    )


def sized_mutter_monitor(connector, width, height, scales):
    """Monitor with a single non-current mode "big" of the given size and supported scales."""
    return ((connector, "VHD", "Virtual", "0"), [("big", width, height, 60.0, 1.0, scales, {})], {})


def sized_monitor(connector, *modes):
    """Monitor in the GetCurrentState format; each mode is (id, width, height, current, scales)."""
    return (
        (connector, "VHD", "Virtual", "0"),
        [(mode_id, width, height, 60.0, 1.0, scales, {"is-current": current}) for mode_id, width, height, current, scales in modes],
        {},
    )


# The monitor properties of an HDR TV in GetCurrentState: underscanning on, BT.2100 (HDR), a full RGB
# range, and others that ApplyMonitorsConfig does not take
HDR_TV = {"is-underscanning": True, "color-mode": 1, "rgb-range": 2, "display-name": "TV", "is-builtin": False}
HDR_TV_SETTINGS = {"underscanning": True, "color-mode": 1, "rgb-range": 2}


def with_properties(monitor, properties):
    """monitor (in the GetCurrentState format) with properties as its monitor properties."""
    return (*monitor[:2], properties)


def placed(left, top, connector, scale=1.0, transform=0, primary=False):
    """Logical monitor in the GetCurrentState format, with one connector."""
    return (left, top, scale, transform, primary, [(connector, "VHD", "Virtual", "0")], {})


def logical(left, primary, *connectors):
    return (left, 0, 1.0, 0, primary, [(connector, "VHD", "Virtual", "0") for connector in connectors], {})


def live_wayland_session(test_case):
    """The environment of a Wayland session whose compositor listens on XDG_RUNTIME_DIR/wayland-0."""
    folder = tempfile.TemporaryDirectory(dir="/tmp")
    test_case.addCleanup(folder.cleanup)
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    test_case.addCleanup(server.close)
    server.bind(str(Path(folder.name) / "wayland-0"))
    server.listen()
    return {"XDG_RUNTIME_DIR": folder.name, "WAYLAND_DISPLAY": "wayland-0"}


class FakeBackend(displays.Backend):
    def __init__(self, outputs):
        self._outputs = outputs

    def outputs(self):
        return self._outputs


class ParseXrandrTest(unittest.TestCase):
    def setUp(self):
        self.outputs = displays.parse_xrandr(XRANDR)

    def test_lists_connected_outputs_only(self):
        self.assertEqual(list(self.outputs), ["HDMI-1", "DP-1"])

    def test_flags_and_ids(self):
        modes = {mode.id: mode for mode in self.outputs["HDMI-1"]}

        self.assertTrue(modes["3440x1440@59.24"].current)
        self.assertTrue(modes["3440x1440@59.24"].preferred)
        self.assertFalse(modes["2560x1080@59.98"].current)
        self.assertFalse(modes["2560x1080@59.98"].preferred)
        self.assertTrue(modes["1920x1080@60.00"].preferred)
        self.assertFalse(modes["1920x1080@59.94"].preferred)
        self.assertTrue(modes["1280x720@60.00"].current)
        self.assertEqual(modes["2560x1080@59.98"].refresh, 59.98)

    def test_skips_interlaced_and_detail_lines(self):
        ids = [mode.id for mode in self.outputs["HDMI-1"]]
        self.assertNotIn("1920x1080@30.00", ids)
        self.assertEqual(len(ids), 5)

    def test_ignores_modes_of_disconnected_and_before_any_output(self):
        all_ids = [mode.id for modes in self.outputs.values() for mode in modes]
        self.assertNotIn("1024x768@60.00", all_ids)
        self.assertNotIn("640x480@60.00", all_ids)

    def test_empty_text(self):
        self.assertEqual(displays.parse_xrandr(""), {})

    def test_ignores_stray_tokens(self):
        text = "HDMI-1 connected\n   800x600   +  60.32 junk 56.25*\n"
        modes = displays.parse_xrandr(text)["HDMI-1"]
        self.assertEqual([(mode.id, mode.current, mode.preferred) for mode in modes], [("800x600@60.32", False, False), ("800x600@56.25", True, False)])


class ParseXrandrEdidsTest(unittest.TestCase):
    def test_reads_the_edid_under_each_output(self):
        edids = displays.parse_xrandr_edids(XRANDR_AMDGPU_VERBOSE)

        self.assertEqual(list(edids), ["DisplayPort-0", "HDMI-A-0"])
        self.assertEqual(edids["HDMI-A-0"], (ROOT / "edid/virtual-monitor.bin").read_bytes())
        self.assertEqual(len(edids["DisplayPort-0"]), 128)
        self.assertEqual(edids["DisplayPort-0"][:10].hex(), "00ffffffffffff0010ac")

    def test_an_output_without_edid_does_not_take_the_next_ones(self):
        text = "HDMI-1 connected\n\tCRTC: 0\nDP-1 connected\n\tEDID: \n\t\t00ff\n\t\tabcd\n\tCTM: 0\n"
        self.assertEqual(displays.parse_xrandr_edids(text), {"DP-1": bytes.fromhex("00ffabcd")})

    def test_no_edid_without_verbose_or_from_a_driver_that_has_none(self):
        self.assertEqual(displays.parse_xrandr_edids(XRANDR), {})
        self.assertEqual(displays.parse_xrandr_edids(""), {})


class ParseXrandrRatesTest(unittest.TestCase):
    def test_joins_the_flags_printed_apart_to_their_rate(self):
        self.assertEqual(
            displays.parse_xrandr_rates(["+", "60.00*", "+", "50.00", "bad"]), [["60.00", "*+"], ["50.00", ""]]
        )


class ParseOtherBackendsTest(unittest.TestCase):
    def test_wlr(self):
        outputs = displays.parse_wlr(WLR)
        modes = outputs["HDMI-A-1"]

        # eDP-1 is off: a mode set on it would not turn it on
        self.assertEqual(list(outputs), ["HDMI-A-1", "HEADLESS-1"])
        self.assertEqual(
            [(mode.id, mode.width, mode.height, mode.refresh, mode.current, mode.preferred) for mode in modes],
            [
                ("3440x1440@59.239", 3440, 1440, 59.239, True, True),
                ("1920x1080@60.000", 1920, 1080, 60.0, False, False),
                ("1280x720@50.000", 1280, 720, 50.0, True, False),
                ("1024x768@75.000", 1024, 768, 75.0, False, True),
            ],
        )
        self.assertEqual(outputs["HEADLESS-1"], [displays.Mode("1280x720@0.000", 1280, 720, 0.0, True, False)])

    def test_wlr_ignores_modes_before_any_output(self):
        self.assertEqual(displays.parse_wlr("    1920x1080 px, 60.000000 Hz\n"), {})

    def test_kscreen(self):
        outputs = displays.parse_kscreen(KSCREEN)

        self.assertEqual(list(outputs), ["HDMI-A-1", "DP-1"])
        first, second = outputs["HDMI-A-1"]
        self.assertEqual((first.id, second.id), ("1", "2"))
        self.assertTrue(first.preferred and not first.current)
        self.assertTrue(second.current and not second.preferred)
        self.assertEqual(outputs["DP-1"], [])

    def test_cosmic(self):
        outputs = displays.parse_cosmic(COSMIC)

        self.assertEqual(list(outputs), ["HDMI-A-1", "DP-2"])
        self.assertEqual(
            outputs["HDMI-A-1"],
            [
                displays.Mode("3440x1440@59.240", 3440, 1440, 59.24, False, True),
                displays.Mode("2360x1640@60.010", 2360, 1640, 60.01, True, False),
                displays.Mode("1920x1080@60.000", 1920, 1080, 60.0, False, False),
            ],
        )
        self.assertEqual(outputs["DP-2"][0].id, "2560x1440@143.912")

    def test_cosmic_ignores_modes_before_any_output(self):
        self.assertEqual(displays.parse_cosmic("    mode 1920 1080 60000\n"), {})

    def test_kscreen_without_outputs(self):
        self.assertEqual(displays.parse_kscreen("{}"), {})

    def test_mutter(self):
        monitors = [mutter_monitor("HDMI-1", ("a", True, False), ("b", False, True)), mutter_monitor("DP-1")]
        outputs = displays.parse_mutter(monitors)

        self.assertEqual(list(outputs), ["HDMI-1", "DP-1"])
        first, second = outputs["HDMI-1"]
        self.assertEqual((first.id, first.width, first.height, first.refresh), ("a", 1920, 1080, 60.0))
        self.assertTrue(first.current and not first.preferred)
        self.assertTrue(second.preferred and not second.current)

    def test_mutter_keeps_the_scales_each_mode_supports(self):
        # Without fractional scaling (GNOME on X11) Mutter lists only whole scales
        monitor = sized_monitor("HDMI-1", ("big", 2360, 1640, True, [1.0, 2.0]), ("small", 1280, 720, False, [1.0]))

        big, small = displays.parse_mutter([monitor])["HDMI-1"]
        self.assertEqual((big.scales, small.scales), ((1.0, 2.0), (1.0,)))
        self.assertEqual(big.supported_scale(1.5), 1.0)
        self.assertEqual(big.supported_scale(1.75), 2.0)

    def test_mutter_leaves_out_interlaced_modes(self):
        # 1080i60 has the size and rate of 1080p60
        progressive = ("1920x1080@60.000", 1920, 1080, 60.0, 1.0, [1.0], {"is-current": True})
        interlaced = ("1920x1080i@60.000", 1920, 1080, 60.0, 1.0, [1.0], {"is-interlaced": True})
        monitor = (("HDMI-1", "TV", "TV", "0"), [interlaced, progressive], {})

        self.assertEqual([mode.id for mode in displays.parse_mutter([monitor])["HDMI-1"]], ["1920x1080@60.000"])

    def test_mutter_keeps_the_variable_rate_copy_of_a_mode_apart(self):
        # A monitor with a variable refresh rate (VRR): Mutter lists each mode again, with refresh-rate-mode
        # "variable" and +vrr at the end of the id (meta-monitor.c, generate_mode_id)
        fixed = ("1920x1080@60.000", 1920, 1080, 60.0, 1.0, [1.0], {"is-preferred": True})
        variable = ("1920x1080@60.000+vrr", 1920, 1080, 60.0, 1.0, [1.0], {"is-current": True, "refresh-rate-mode": "variable"})
        other = ("1920x1080@50.000", 1920, 1080, 50.0, 1.0, [1.0], {"refresh-rate-mode": "fixed"})
        monitor = (("DP-1", "Monitor", "Monitor", "0"), [fixed, variable, other], {})

        modes = displays.parse_mutter([monitor])["DP-1"]
        self.assertEqual([(mode.id, mode.variable_rate, mode.current) for mode in modes], [
            ("1920x1080@60.000", False, False),
            ("1920x1080@60.000+vrr", True, True),
            ("1920x1080@50.000", False, False),
        ])
        self.assertNotEqual(modes[0].identity, modes[1].identity)
        self.assertEqual(modes[0].size_and_rate, modes[1].size_and_rate)

    def test_normalize_matches_kernel_and_mutter_names(self):
        self.assertEqual(displays.normalize("HDMI-A-1"), "HDMI-1")
        self.assertEqual(displays.normalize("DP-2"), "DP-2")
        self.assertEqual(displays.normalize(None), "")


class AutoScaleTest(unittest.TestCase):
    def test_tablet_modes_scale(self):
        for width, height in ((2360, 1640), (2560, 1600), (2048, 1536), (1640, 2360)):
            with self.subTest(size=(width, height)):
                self.assertEqual(displays.auto_scale(width, height), 1.5)

    def test_other_modes_keep_1x(self):
        for width, height in ((3440, 1440), (3008, 1260), (1920, 1200), (1920, 1080), (2700, 1500)):
            with self.subTest(size=(width, height)):
                self.assertEqual(displays.auto_scale(width, height), 1.0)

    def test_find_mode_looks_up_the_mode(self):
        ipad = displays.Mode("ipad", 2360, 1640, 60.0, False, False)
        backend = FakeBackend({"HDMI-1": [ipad]})

        self.assertIs(backend.find_mode("HDMI-1", "ipad"), ipad)
        self.assertIsNone(backend.find_mode("HDMI-1", "missing"))
        self.assertIsNone(backend.find_mode("DP-1", "ipad"))

    def test_size_and_rate_leave_out_the_id_and_the_flags(self):
        self.assertEqual(displays.Mode("ipad", 2360, 1640, 60.0, True, False).size_and_rate, (2360, 1640, 60.0))

    def test_identity_adds_whether_the_rate_is_variable(self):
        self.assertEqual(displays.Mode("ipad", 2360, 1640, 60.0, True, False).identity, (2360, 1640, 60.0, False))
        variable = displays.Mode("ipad+vrr", 2360, 1640, 60.0, True, False, (), True)
        self.assertEqual(variable.identity, (2360, 1640, 60.0, True))

    def test_a_mode_takes_any_scale_unless_the_backend_lists_some(self):
        mode = displays.Mode("ipad", 2360, 1640, 60.0, True, False)
        self.assertEqual(mode.scales, ())
        self.assertEqual(mode.supported_scale(1.3), 1.3)

    def test_a_mode_with_listed_scales_takes_the_closest_one(self):
        # Mutter without fractional scaling (GNOME on X11) lists only whole scales
        mode = displays.Mode("ipad", 2360, 1640, 60.0, True, False, (1.0, 2.0, 3.0))
        cases = ((1.0, 1.0), (1.25, 1.0), (1.75, 2.0), (2.0, 2.0), (2.75, 3.0), (4.0, 3.0))
        for wanted, expected in cases:
            with self.subTest(wanted=wanted):
                self.assertEqual(mode.supported_scale(wanted), expected)

    def test_nearest_rate_takes_the_closest_rate_of_the_size(self):
        modes = [
            displays.Mode("small", 1280, 720, 59.97, False, False),
            displays.Mode("tall", 1920, 1200, 59.97, False, False),
            displays.Mode("slow", 1920, 1080, 50.0, False, False),
            displays.Mode("near", 1920, 1080, 59.94, False, False),
            displays.Mode("fast", 1920, 1080, 75.0, False, False),
        ]
        cases = ((59.97, "near"), (52.0, "slow"), (70.0, "fast"), (50.0, "slow"))
        for refresh, expected in cases:
            with self.subTest(refresh=refresh):
                self.assertEqual(displays.nearest_rate(modes, (1920, 1080, refresh, False)).id, expected)

        self.assertIsNone(displays.nearest_rate(modes, (2560, 1080, 59.97, False)))
        self.assertIsNone(displays.nearest_rate([], (1920, 1080, 60.0, False)))

    def test_nearest_rate_takes_the_same_kind_of_rate(self):
        fixed = displays.Mode("fixed", 1920, 1080, 60.0, False, False)
        variable = displays.Mode("fixed+vrr", 1920, 1080, 60.0, False, False, (), True)
        slower = displays.Mode("slower+vrr", 1920, 1080, 59.0, False, False, (), True)
        for listed in ([fixed, variable, slower], [slower, variable, fixed]):
            with self.subTest(listed=[mode.id for mode in listed]):
                self.assertIs(displays.nearest_rate(listed, (1920, 1080, 60.0, False)), fixed)
                self.assertIs(displays.nearest_rate(listed, (1920, 1080, 60.0, True)), variable)
                # A closer rate comes before the kind
                self.assertIs(displays.nearest_rate(listed, (1920, 1080, 59.1, False)), slower)

    def test_find_listed_takes_the_id_the_output_gives_it_now(self):
        renumbered = displays.Mode("2", 2360, 1640, 60.0, False, False)
        backend = FakeBackend({"HDMI-1": [displays.Mode("1", 2880, 1800, 56.3, True, False), renumbered]})

        self.assertIs(backend.find_listed("HDMI-1", (2360, 1640, 60.0, False)), renumbered)
        for other in ((2361, 1640, 60.0, False), (2360, 1641, 60.0, False), (2360, 1640, 59.94, False), (2360, 1640, 60.0, True)):
            with self.subTest(other=other):
                self.assertIsNone(backend.find_listed("HDMI-1", other))

        self.assertIsNone(backend.find_listed("DP-1", (2360, 1640, 60.0, False)))


class ModeChangeTest(unittest.TestCase):
    def test_defaults_to_1x(self):
        self.assertEqual(displays.ModeChange("HDMI-1", "m").scale, 1.0)

    def test_refuses_scale_that_is_not_positive_and_finite(self):
        for scale in (0, -1.5, float("nan"), float("inf"), float("-inf")):
            with self.subTest(scale=scale), self.assertRaisesRegex(ValueError, f"^The scale must be positive and finite: {scale:g}$"):
                displays.ModeChange("HDMI-1", "m", scale)

    def test_takes_a_positive_finite_scale(self):
        for scale in (0.25, 1.0, 4.0):
            with self.subTest(scale=scale):
                self.assertEqual(displays.ModeChange("HDMI-1", "m", scale).scale, scale)

    def test_valid_scale_is_positive_and_finite(self):
        cases = ((1.25, True), (5e-324, True), (1e308, True), (0.0, False), (-1.0, False), (float("nan"), False), (float("inf"), False), (float("-inf"), False))
        for scale, expected in cases:
            with self.subTest(scale=scale):
                self.assertIs(displays.valid_scale(scale), expected)


def write_status(folder, user):
    """A /proc status whose Uid line has user as the real id, then other effective, saved and
    filesystem ids, as a setuid program has."""
    lines = ["Name:\tprogram", "Umask:\t0022", "Pid:\t100", f"Uid:\t{user}\t{user + 1}\t{user + 2}\t{user + 3}", f"Gid:\t{user + 4}\t{user + 4}\t{user + 4}\t{user + 4}"]
    (folder / "status").write_text("\n".join(lines) + "\n")


def fake_processes(test_case, *names):
    """A /proc with one folder per program name, run by this user, plus one whose process ended (no
    cmdline). Each comm is the one of a NixOS wrapper, which only argv[0] in cmdline sees through."""
    folder = tempfile.TemporaryDirectory()
    test_case.addCleanup(folder.cleanup)
    processes = Path(folder.name)
    for process_id, name in enumerate(names, 100):
        (processes / str(process_id)).mkdir()
        (processes / str(process_id) / "comm").write_text(f".{name}-w\n")
        (processes / str(process_id) / "cmdline").write_bytes(f"/nix/store/abc-{name}/bin/{name}\0--option\0".encode())
        write_status(processes / str(process_id), os.getuid())

    (processes / "99").mkdir()
    (processes / "self").mkdir()
    (processes / "self" / "cmdline").write_bytes(b"xfsettingsd\0")
    patcher = mock.patch.object(displays, "PROCESSES", processes)
    patcher.start()
    test_case.addCleanup(patcher.stop)


def xfconf_command(name, value):
    return ["xfconf-query", "-c", "xsettings", "-p", name, "-n", "-t", "int", "-s", value]


class SetXfceScaleTest(unittest.TestCase):
    def test_sets_the_window_factor_and_dpi_from_scale(self):
        fake_processes(self, "bash", "xfsettingsd")
        with mock.patch("shutil.which", return_value="/usr/bin/xfconf-query") as which, mock.patch.object(displays, "run") as run:
            displays.set_xfce_scale(2.5)

        self.assertEqual(
            run.call_args_list,
            [
                mock.call(xfconf_command("/Gdk/WindowScalingFactor", "2"), timeout=displays.APPLY_TIMEOUT_SECONDS),
                mock.call(xfconf_command("/Xft/DPI", "120"), timeout=displays.APPLY_TIMEOUT_SECONDS),
            ],
        )
        which.assert_called_once_with("xfconf-query")

    def test_the_window_factor_takes_the_whole_part_and_the_dpi_the_rest(self):
        """GTK draws the text at the factor times the DPI over 96: factor 2 and DPI 144 is 3x."""
        self.assertEqual(displays.xfce_scaling(1), (1, 96))
        self.assertEqual(displays.xfce_scaling(1.5), (1, 144))
        self.assertEqual(displays.xfce_scaling(1.99), (1, 191))
        self.assertEqual(displays.xfce_scaling(2), (2, 96))
        self.assertEqual(displays.xfce_scaling(2.5), (2, 120))
        self.assertEqual(displays.xfce_scaling(3), (3, 96))

    def test_a_scale_below_1_keeps_the_window_factor_at_1(self):
        self.assertEqual(displays.xfce_scaling(0.75), (1, 72))

    def test_skips_without_xfconf(self):
        fake_processes(self, "xfsettingsd")
        with mock.patch("shutil.which", return_value=None), mock.patch.object(displays, "run") as run:
            displays.set_xfce_scale(1.5)

        run.assert_not_called()

    def test_skips_outside_xfce(self):
        """i3 or MATE may have xfconf installed, but no xfsettingsd applies the setting."""
        fake_processes(self, "bash", "i3", "xfsettingsd-not")
        with mock.patch("shutil.which", return_value="/usr/bin/xfconf-query"), mock.patch.object(displays, "run") as run:
            displays.set_xfce_scale(1.5)

        run.assert_not_called()

    def test_running_reads_the_command_name(self):
        fake_processes(self, "xfsettingsd")
        self.assertIs(displays.running("xfsettingsd"), True)
        self.assertIs(displays.running("bash"), False)
        self.assertIsNone(displays.process(displays.PROCESSES / "99"))

    def test_process_names_argv0_even_when_it_is_not_utf8(self):
        fake_processes(self)
        folder = displays.PROCESSES / "200"
        folder.mkdir()
        (folder / "cmdline").write_bytes(b"/usr/bin/caf\xe9\0")
        write_status(folder, os.getuid())
        self.assertEqual(displays.process(folder), (os.getuid(), "caf\udce9"))

    def test_process_takes_the_real_user_of_its_status_not_the_folder_owner(self):
        """kwin_wayland has file capabilities, so the kernel gives its /proc folder to root."""
        fake_processes(self, "kwin_wayland")
        folder = displays.PROCESSES / "100"
        owner = os.getuid() + 10
        write_status(folder, owner)
        self.assertNotEqual(folder.stat().st_uid, owner)
        self.assertEqual(displays.process(folder), (owner, "kwin_wayland"))
        self.assertIs(displays.running("kwin_wayland"), False)
        with mock.patch("os.getuid", return_value=owner):
            self.assertIs(displays.running("kwin_wayland"), True)

    def test_process_that_ends_before_its_status_is_read_is_none(self):
        fake_processes(self, "kwin_wayland")
        folder = displays.PROCESSES / "100"
        (folder / "status").unlink()
        self.assertIsNone(displays.process(folder))

    def test_running_takes_a_process_of_another_user_for_none(self):
        fake_processes(self, "xfsettingsd")
        with mock.patch("os.getuid", return_value=os.getuid() + 1):
            self.assertIs(displays.running("xfsettingsd"), False)

    def test_running_takes_any_of_the_names(self):
        fake_processes(self, "kwin_x11")
        self.assertIs(displays.running("kwin_wayland", "kwin_x11"), True)


def change(connector, mode_id, scale=1.0):
    return displays.ModeChange(connector, mode_id, scale)


class MutterScaleTest(unittest.TestCase):
    def test_picks_closest_supported_scale(self):
        cases = (([1.0, 1.25, 1.5, 2.0], 1.5, 1.5), ([1.0, 2.0], 1.5, 1.0), ([2.0], 1.0, 2.0), ([1.0, 1.25, 2.0], 1.25, 1.25))
        for scales, wanted, expected in cases:
            with self.subTest(scales=scales, wanted=wanted):
                outputs = displays.parse_mutter([sized_mutter_monitor("HDMI-1", 2360, 1640, scales)])
                self.assertEqual(displays.mutter_scale(outputs, change("HDMI-1", "big", wanted)), expected)

    def test_unknown_mode_is_1x(self):
        outputs = displays.parse_mutter([sized_mutter_monitor("HDMI-1", 2360, 1640, [1.5])])
        self.assertEqual(displays.mutter_scale(outputs, change("HDMI-1", "other", 1.5)), 1.0)
        self.assertEqual(displays.mutter_scale(outputs, change("DP-1", "big", 1.5)), 1.0)

    def test_layout_scales_only_the_target_connector_and_keeps_every_rotation(self):
        monitors = [sized_monitor("HDMI-1", ("big", 2360, 1640, True, [1.0, 1.5])), mutter_monitor("DP-1", ("c", True, False))]
        hdmi_logical = placed(0, 0, "HDMI-1", transform=2, primary=True)
        dp_logical = placed(2360, 0, "DP-1", scale=2.0, transform=2)
        layout = displays.mutter_layout(monitors, [hdmi_logical, dp_logical], change("HDMI-1", "big", 1.5), displays.MUTTER_PHYSICAL_LAYOUT)
        self.assertEqual(
            layout,
            [(0, 0, 1.5, 2, True, [("HDMI-1", "big", {})]), (2360, 0, 2.0, 2, False, [("DP-1", "c", {})])],
        )

    def test_layout_adds_missing_connector_with_its_scale_and_no_rotation(self):
        monitors = [sized_mutter_monitor("HDMI-1", 2360, 1640, [1.0, 1.5])]
        layout = displays.mutter_layout(monitors, [], change("HDMI-1", "big", 1.5), displays.MUTTER_PHYSICAL_LAYOUT)
        self.assertEqual(layout, [(0, 0, 1.5, 0, True, [("HDMI-1", "big", {})])])


def laptop_and_virtual():
    """A laptop panel of 1366x768, on which Mutter takes only scale 1 (a scale must leave 600x600), and
    the virtual monitor at 3840x2160, both on; each has another mode that is not current."""
    return [
        sized_monitor("eDP-1", ("panel", 1366, 768, True, [1.0]), ("fhd", 1920, 1080, False, [1.0, 2.0])),
        sized_monitor("HDMI-1", ("uhd", 3840, 2160, True, [1.0, 2.0]), ("wqhd", 2560, 1440, False, [1.0, 2.0])),
    ]


def output_scales(outputs):
    return {connector: [mode.scales for mode in modes] for connector, modes in outputs.items()}


class MutterGlobalScaleTest(unittest.TestCase):
    """With global-scale-required (X11) every logical monitor takes the one scale, and Mutter checks it
    against the current mode of each monitor."""

    GLOBAL = {"global-scale-required": True}

    def test_a_mode_keeps_only_the_scales_the_current_modes_of_the_others_support(self):
        outputs = displays.mutter_outputs(laptop_and_virtual(), self.GLOBAL)
        # the panel's own modes keep the scales the current mode of HDMI-1 supports, 1 and 2
        self.assertEqual(output_scales(outputs), {"eDP-1": [(1.0,), (1.0, 2.0)], "HDMI-1": [(1.0,), (1.0,)]})
        self.assertEqual(outputs["HDMI-1"][0].supported_scale(2.0), 1.0)
        self.assertEqual(displays.mutter_scale(outputs, change("HDMI-1", "uhd", 2.0)), 1.0)

    def test_every_monitor_that_is_on_counts(self):
        monitors = [*laptop_and_virtual()[1:], sized_monitor("DP-1", ("own", 1920, 1080, True, [1.0, 2.0, 3.0]))]
        monitors.append(sized_monitor("DP-2", ("own", 1920, 1080, True, [1.0, 3.0])))
        outputs = displays.mutter_outputs(monitors, self.GLOBAL)
        self.assertEqual(output_scales(outputs)["HDMI-1"], [(1.0,), (1.0,)])
        self.assertEqual(output_scales(outputs)["DP-1"], [(1.0,)])

    def test_scales_every_monitor_supports_stay(self):
        monitors = [sized_monitor("eDP-1", ("panel", 2560, 1600, True, [1.0, 2.0])), laptop_and_virtual()[1]]
        outputs = displays.mutter_outputs(monitors, self.GLOBAL)
        self.assertEqual(output_scales(outputs), {"eDP-1": [(1.0, 2.0)], "HDMI-1": [(1.0, 2.0), (1.0, 2.0)]})
        self.assertEqual(displays.mutter_scale(outputs, change("HDMI-1", "uhd", 2.0)), 2.0)

    def test_a_monitor_that_is_off_does_not_count(self):
        monitors = laptop_and_virtual()
        monitors[0] = sized_monitor("eDP-1", ("panel", 1366, 768, False, [1.0]))
        outputs = displays.mutter_outputs(monitors, self.GLOBAL)
        self.assertEqual(output_scales(outputs)["HDMI-1"], [(1.0, 2.0), (1.0, 2.0)])

    def test_an_interlaced_current_mode_counts(self):
        # A TV at 1920x1080i takes only 1: parse_mutter leaves its mode out, but Mutter checks the scale against it
        interlaced = ("1920x1080i@60.000", 1920, 1080, 60.0, 1.0, [1.0], {"is-current": True, "is-interlaced": True})
        progressive = ("1920x1080@60.000", 1920, 1080, 60.0, 1.0, [1.0, 2.0], {})
        monitors = [(("HDMI-2", "TV", "TV", "0"), [interlaced, progressive], {}), laptop_and_virtual()[1]]

        outputs = displays.mutter_outputs(monitors, self.GLOBAL)
        self.assertEqual(output_scales(outputs), {"HDMI-2": [(1.0, 2.0)], "HDMI-1": [(1.0,), (1.0,)]})
        self.assertEqual(displays.mutter_scale(outputs, change("HDMI-1", "uhd", 2.0)), 1.0)

    def test_current_scales_read_every_current_mode(self):
        interlaced = ("1920x1080i@60.000", 1920, 1080, 60.0, 1.0, [1.0], {"is-current": True, "is-interlaced": True})
        monitors = [(("HDMI-2", "TV", "TV", "0"), [interlaced], {}), *laptop_and_virtual()]
        monitors.append(sized_monitor("DP-1", ("own", 1920, 1080, False, [1.0, 2.0])))
        self.assertEqual(displays.current_scales(monitors), {"HDMI-2": [1.0], "eDP-1": [1.0], "HDMI-1": [1.0, 2.0]})

    def test_without_global_scale_each_monitor_keeps_its_own_scales(self):
        for properties in ({}, {"global-scale-required": False}):
            with self.subTest(properties=properties):
                outputs = displays.mutter_outputs(laptop_and_virtual(), properties)
                self.assertEqual(output_scales(outputs), {"eDP-1": [(1.0,), (1.0, 2.0)], "HDMI-1": [(1.0, 2.0), (1.0, 2.0)]})
                self.assertEqual(displays.mutter_scale(outputs, change("HDMI-1", "uhd", 2.0)), 2.0)


class MutterLayoutTest(unittest.TestCase):
    def test_changes_only_the_target_connector(self):
        monitors = [mutter_monitor("HDMI-1", ("a", True, False), ("b", False, False)), mutter_monitor("DP-1", ("c", True, False))]
        layout = displays.mutter_layout(
            monitors, [logical(0, True, "HDMI-1"), logical(1920, False, "DP-1")], change("HDMI-1", "b"), displays.MUTTER_PHYSICAL_LAYOUT
        )
        self.assertEqual(
            layout,
            [(0, 0, 1.0, 0, True, [("HDMI-1", "b", {})]), (1920, 0, 1.0, 0, False, [("DP-1", "c", {})])],
        )

    def test_drops_logical_monitors_without_current_mode(self):
        monitors = [mutter_monitor("HDMI-1", ("a", True, False)), mutter_monitor("DP-1", ("c", False, False))]
        layout = displays.mutter_layout(
            monitors, [logical(0, True, "HDMI-1"), logical(1, False, "DP-1")], change("HDMI-1", "a"), displays.MUTTER_PHYSICAL_LAYOUT
        )
        self.assertEqual(layout, [(0, 0, 1.0, 0, True, [("HDMI-1", "a", {})])])

    def test_adds_connector_missing_from_layout_as_primary_when_alone(self):
        monitors = [mutter_monitor("HDMI-1", ("a", False, True))]
        layout = displays.mutter_layout(monitors, [], change("HDMI-1", "a"), displays.MUTTER_PHYSICAL_LAYOUT)
        self.assertEqual(layout, [(0, 0, 1.0, 0, True, [("HDMI-1", "a", {})])])

    def test_adds_connector_missing_from_layout_as_secondary_on_the_right(self):
        monitors = [mutter_monitor("HDMI-1", ("a", False, True)), mutter_monitor("DP-1", ("c", True, False))]
        layout = displays.mutter_layout(monitors, [logical(0, True, "DP-1")], change("HDMI-1", "a"), displays.MUTTER_PHYSICAL_LAYOUT)
        self.assertEqual(layout, [(0, 0, 1.0, 0, True, [("DP-1", "c", {})]), (1920, 0, 1.0, 0, False, [("HDMI-1", "a", {})])])

    def test_a_connector_that_was_off_goes_right_of_the_scaled_logical_layout(self):
        monitors = [mutter_monitor("HDMI-1", ("a", False, True)), mutter_monitor("DP-1", ("c", True, False))]
        dp_logical = placed(0, 0, "DP-1", scale=2.0, primary=True)
        layout = displays.mutter_layout(monitors, [dp_logical], change("HDMI-1", "a"), displays.MUTTER_LOGICAL_LAYOUT)
        self.assertEqual(layout[-1], (960, 0, 1.0, 0, False, [("HDMI-1", "a", {})]))

    def stacked(self):
        """DP-1 1920x1080 on top of DP-2 2560x1440, and HDMI-1, off, with a mode of 1920x1080."""
        monitors = [
            sized_monitor("DP-1", ("c", 1920, 1080, True, [1.0])),
            sized_monitor("DP-2", ("d", 2560, 1440, True, [1.0])),
            sized_monitor("HDMI-1", ("a", 1920, 1080, False, [1.0])),
        ]
        return monitors, [placed(0, 0, "DP-1", primary=True), placed(0, 1080, "DP-2")]

    def test_a_connector_that_was_off_goes_at_the_top_of_the_monitor_that_reaches_furthest_right(self):
        # At (2560, 0) it would touch DP-1 not at all and DP-2 only at a corner: "not adjacent"
        monitors, logical_monitors = self.stacked()
        layout = displays.mutter_layout(monitors, logical_monitors, change("HDMI-1", "a"), displays.MUTTER_PHYSICAL_LAYOUT)
        self.assertEqual(
            layout,
            [
                (0, 0, 1.0, 0, True, [("DP-1", "c", {})]),
                (0, 1080, 1.0, 0, False, [("DP-2", "d", {})]),
                (2560, 1080, 1.0, 0, False, [("HDMI-1", "a", {})]),
            ],
        )
        self.assertIs(displays.valid(layout_areas(monitors, layout, displays.MUTTER_PHYSICAL_LAYOUT)), True)

    def test_a_connector_that_was_off_goes_in_a_row_when_mutter_would_refuse_the_layout(self):
        # DP-2 touches no other: the layout is refused as it is, so all of them stand in one row
        monitors, _logical_monitors = self.stacked()
        logical_monitors = [placed(0, 0, "DP-1", primary=True), placed(5000, 5000, "DP-2")]
        layout = displays.mutter_layout(monitors, logical_monitors, change("HDMI-1", "a"), displays.MUTTER_PHYSICAL_LAYOUT)
        self.assertEqual([(item[5][0][0], item[0], item[1]) for item in layout], [("DP-1", 0, 0), ("DP-2", 1920, 0), ("HDMI-1", 4480, 0)])
        self.assertIs(displays.valid(layout_areas(monitors, layout, displays.MUTTER_PHYSICAL_LAYOUT)), True)


class MutterMonitorPropertiesTest(unittest.TestCase):
    """Mutter gives a monitor sent without underscanning, color-mode or rgb-range its default: a switch
    would turn HDR off on another monitor, drop a TV's underscanning and reset a hand-set RGB range."""

    def test_settings_take_the_properties_under_the_names_apply_takes(self):
        monitors = [with_properties(mutter_monitor("DP-1", ("c", True, False)), HDR_TV), mutter_monitor("HDMI-1", ("a", True, False))]
        self.assertEqual(displays.monitor_settings(monitors), {"DP-1": HDR_TV_SETTINGS, "HDMI-1": {}})

    def test_each_property_on_its_own(self):
        # Mutter reports is-underscanning only on a monitor that supports underscanning, on or off
        cases = (
            ("is-underscanning", True, "underscanning"),
            ("is-underscanning", False, "underscanning"),
            ("color-mode", 2, "color-mode"),
            ("rgb-range", 3, "rgb-range"),
        )
        for reported, value, applied in cases:
            with self.subTest(property=reported, value=value):
                monitor = with_properties(mutter_monitor("DP-1", ("c", True, False)), {reported: value})
                self.assertEqual(displays.monitor_settings([monitor]), {"DP-1": {applied: value}})

    def test_a_switch_keeps_the_properties_of_every_monitor(self):
        monitors = [
            with_properties(mutter_monitor("HDMI-1", ("a", True, False), ("b", False, False)), {"rgb-range": 3}),
            with_properties(mutter_monitor("DP-1", ("c", True, False)), HDR_TV),
            mutter_monitor("DP-2", ("d", True, False)),
        ]
        logical_monitors = [logical(0, True, "HDMI-1"), logical(1920, False, "DP-1"), logical(3840, False, "DP-2")]
        layout = displays.mutter_layout(monitors, logical_monitors, change("HDMI-1", "b"), displays.MUTTER_PHYSICAL_LAYOUT)
        self.assertEqual(
            [item[5] for item in layout],
            [[("HDMI-1", "b", {"rgb-range": 3})], [("DP-1", "c", HDR_TV_SETTINGS)], [("DP-2", "d", {})]],
        )

    def test_a_connector_that_was_off_keeps_its_properties(self):
        monitors = [with_properties(mutter_monitor("HDMI-1", ("a", False, True)), HDR_TV), mutter_monitor("DP-1", ("c", True, False))]
        for logical_monitors in ([], [logical(0, True, "DP-1")]):
            with self.subTest(others=len(logical_monitors)):
                layout = displays.mutter_layout(monitors, logical_monitors, change("HDMI-1", "a"), displays.MUTTER_PHYSICAL_LAYOUT)
                self.assertEqual(layout[-1][5], [("HDMI-1", "a", HDR_TV_SETTINGS)])

    def test_variant_layout_wraps_each_property_in_its_dbus_type(self):
        layout = [(0, 0, 1.0, 0, True, [("DP-1", "c", HDR_TV_SETTINGS), ("DP-2", "d", {})]), (1920, 0, 2.0, 1, False, [("HDMI-1", "a", {})])]
        wrapped = displays.variant_layout(layout, fake_gi.Variant)
        properties = {"underscanning": fake_gi.Variant("b", True), "color-mode": fake_gi.Variant("u", 1), "rgb-range": fake_gi.Variant("u", 2)}
        self.assertEqual(
            wrapped,
            [(0, 0, 1.0, 0, True, [("DP-1", "c", properties), ("DP-2", "d", {})]), (1920, 0, 2.0, 1, False, [("HDMI-1", "a", {})])],
        )


class MutterPositionsTest(unittest.TestCase):
    """Mutter refuses logical monitors that overlap or leave a gap, so a new size moves the others."""

    MODES = (("small", 1920, 1080, True, [1.0, 1.25]), ("big", 2560, 1440, False, [1.0, 1.25]), ("odd", 1366, 768, False, [1.0, 1.25]))

    def monitors(self):
        return [
            sized_monitor("HDMI-1", *self.MODES),
            sized_monitor("DP-1", ("c", 1920, 1080, True, [1.0])),
            sized_monitor("DP-2", ("d", 1920, 1080, True, [1.0])),
        ]

    def positions(self, logical, mode_id, layout_mode, scale=1.0):
        layout = displays.mutter_layout(self.monitors(), logical, change("HDMI-1", mode_id, scale), layout_mode)
        return [(item[5][0][0], item[0], item[1]) for item in layout]

    def test_a_wider_mode_moves_the_monitor_on_its_right(self):
        logical = [placed(0, 0, "HDMI-1", primary=True), placed(1920, 0, "DP-1")]
        self.assertEqual(self.positions(logical, "big", displays.MUTTER_PHYSICAL_LAYOUT), [("HDMI-1", 0, 0), ("DP-1", 2560, 0)])

    def test_a_narrower_mode_closes_the_gap(self):
        logical = [placed(0, 0, "HDMI-1", primary=True), placed(1920, 0, "DP-1")]
        self.assertEqual(self.positions(logical, "odd", displays.MUTTER_PHYSICAL_LAYOUT), [("HDMI-1", 0, 0), ("DP-1", 1366, 0)])

    def test_moves_the_monitors_below_and_leaves_the_ones_on_the_left(self):
        logical = [placed(0, 0, "DP-1"), placed(1920, 0, "HDMI-1", primary=True), placed(1920, 1080, "DP-2")]
        self.assertEqual(
            self.positions(logical, "big", displays.MUTTER_PHYSICAL_LAYOUT),
            [("DP-1", 0, 0), ("HDMI-1", 1920, 0), ("DP-2", 1920, 1440)],
        )

    def test_the_logical_layout_divides_the_size_by_the_scale(self):
        beside = [placed(0, 0, "HDMI-1", primary=True), placed(1920, 0, "DP-1")]
        below = [placed(0, 0, "HDMI-1", primary=True), placed(0, 1080, "DP-2")]
        self.assertEqual(self.positions(beside, "odd", displays.MUTTER_LOGICAL_LAYOUT, 1.25), [("HDMI-1", 0, 0), ("DP-1", 1093, 0)])
        self.assertEqual(self.positions(below, "odd", displays.MUTTER_LOGICAL_LAYOUT, 1.25), [("HDMI-1", 0, 0), ("DP-2", 0, 614)])

    def test_a_quarter_turn_swaps_width_and_height(self):
        for transform in displays.MUTTER_QUARTER_TURNS:
            with self.subTest(transform=transform):
                logical = [placed(0, 0, "HDMI-1", transform=transform, primary=True), placed(1080, 0, "DP-1")]
                self.assertEqual(
                    self.positions(logical, "big", displays.MUTTER_PHYSICAL_LAYOUT), [("HDMI-1", 0, 0), ("DP-1", 1440, 0)]
                )

    def test_a_half_turn_keeps_width_and_height(self):
        logical = [placed(0, 0, "HDMI-1", transform=2, primary=True), placed(1920, 0, "DP-1")]
        self.assertEqual(self.positions(logical, "big", displays.MUTTER_PHYSICAL_LAYOUT), [("HDMI-1", 0, 0), ("DP-1", 2560, 0)])

    def test_a_monitor_touching_only_another_that_moves_keeps_touching_it(self):
        # DP-2 touches HDMI-1 only at a corner: moved on both axes, it would leave a gap below DP-1,
        # and Mutter refuses a monitor that touches no other along an edge
        logical = [placed(0, 0, "HDMI-1", primary=True), placed(1920, 0, "DP-1"), placed(1920, 1080, "DP-2")]
        self.assertEqual(
            self.positions(logical, "big", displays.MUTTER_PHYSICAL_LAYOUT),
            [("HDMI-1", 0, 0), ("DP-1", 2560, 0), ("DP-2", 2560, 1080)],
        )
        self.assertEqual(
            self.positions(logical, "odd", displays.MUTTER_PHYSICAL_LAYOUT),
            [("HDMI-1", 0, 0), ("DP-1", 1366, 0), ("DP-2", 1366, 1080)],
        )

    def test_a_monitor_right_of_the_one_below_moves_down_with_it(self):
        logical = [placed(0, 0, "HDMI-1", primary=True), placed(1920, 1080, "DP-1"), placed(0, 1080, "DP-2")]
        self.assertEqual(
            self.positions(logical, "big", displays.MUTTER_PHYSICAL_LAYOUT),
            [("HDMI-1", 0, 0), ("DP-1", 1920, 1440), ("DP-2", 0, 1440)],
        )

    def test_a_row_of_monitors_moves_together(self):
        logical = [placed(0, 0, "HDMI-1", primary=True), placed(1920, 0, "DP-1"), placed(3840, 0, "DP-2")]
        self.assertEqual(
            self.positions(logical, "big", displays.MUTTER_PHYSICAL_LAYOUT),
            [("HDMI-1", 0, 0), ("DP-1", 2560, 0), ("DP-2", 4480, 0)],
        )

    def test_a_monitor_below_two_moves_with_the_changed_one(self):
        # DP-2 touches HDMI-1 and DP-1: it takes the shift of HDMI-1, the nearer one, and overlaps neither
        monitors = [*self.monitors()[:2], sized_monitor("DP-2", ("d", 3840, 1080, True, [1.0]))]
        logical = [placed(0, 0, "HDMI-1", primary=True), placed(1920, 0, "DP-1"), placed(0, 1080, "DP-2")]
        layout = displays.mutter_layout(monitors, logical, change("HDMI-1", "big"), displays.MUTTER_PHYSICAL_LAYOUT)
        self.assertEqual([(item[5][0][0], item[0], item[1]) for item in layout], [("HDMI-1", 0, 0), ("DP-1", 2560, 0), ("DP-2", 0, 1440)])

    def test_a_monitor_apart_from_the_changed_one_puts_them_in_a_row(self):
        # DP-2 touches no other: it stays, and Mutter would refuse that, so they go in a row instead
        logical = [placed(0, 0, "HDMI-1", primary=True), placed(1920, 0, "DP-1"), placed(5000, 5000, "DP-2")]
        self.assertEqual(
            self.positions(logical, "big", displays.MUTTER_PHYSICAL_LAYOUT),
            [("HDMI-1", 0, 0), ("DP-1", 2560, 0), ("DP-2", 4480, 0)],
        )

    def test_size_of_an_unlisted_mode_is_zero(self):
        self.assertEqual(displays.mode_size(self.monitors(), "HDMI-1", "missing"), (0, 0))
        self.assertEqual(displays.mode_size(self.monitors(), "DP-9", "big"), (0, 0))
        self.assertEqual(displays.mode_size(self.monitors(), "HDMI-1", "big"), (2560, 1440))


def layout_areas(monitors, layout, layout_mode):
    """The area each logical monitor of a layout for ApplyMonitorsConfig takes."""
    areas = []
    for left, top, scale, transform, _primary, members in layout:
        width, height = displays.layout_size(displays.mode_size(monitors, members[0][0], members[0][1]), scale, transform, layout_mode)
        areas.append(displays.Area(left, top, width, height))

    return areas


class MutterSmallerModeTest(unittest.TestCase):
    """A smaller mode leaves less edge to touch: the others still touch and do not overlap."""

    HDMI = ("HDMI-1", ("full", 1920, 1080, True, [1.0]), ("small", 1280, 720, False, [1.0]))

    def positions(self, sizes, logical):
        """Positions after HDMI-1 goes from 1920x1080 to 1280x720, checking that Mutter takes them."""
        monitors = [sized_monitor(*self.HDMI)]
        for connector, (width, height) in sizes.items():
            monitors.append(sized_monitor(connector, ("own", width, height, True, [1.0])))

        layout = displays.mutter_layout(monitors, logical, change("HDMI-1", "small"), displays.MUTTER_PHYSICAL_LAYOUT)
        self.assertIs(displays.valid(layout_areas(monitors, layout, displays.MUTTER_PHYSICAL_LAYOUT)), True)
        return [(item[5][0][0], item[0], item[1]) for item in layout]

    def test_a_monitor_on_the_right_past_the_new_bottom_slides_up_to_the_top(self):
        logical = [placed(0, 0, "HDMI-1", primary=True), placed(1920, 900, "DP-1")]
        self.assertEqual(self.positions({"DP-1": (1920, 1080)}, logical), [("HDMI-1", 0, 0), ("DP-1", 1280, 0)])

    def test_a_shorter_monitor_slides_up_until_the_bottoms_line_up(self):
        logical = [placed(0, 0, "HDMI-1", primary=True), placed(1920, 900, "DP-1")]
        self.assertEqual(self.positions({"DP-1": (1920, 300)}, logical), [("HDMI-1", 0, 0), ("DP-1", 1280, 420)])

    def test_a_monitor_on_the_left_slides_too(self):
        logical = [placed(0, 900, "DP-1"), placed(1920, 0, "HDMI-1", primary=True)]
        self.assertEqual(self.positions({"DP-1": (1920, 1080)}, logical), [("DP-1", 0, 0), ("HDMI-1", 1920, 0)])

    def test_a_monitor_above_slides_left(self):
        logical = [placed(1500, 0, "DP-1"), placed(0, 1080, "HDMI-1", primary=True)]
        self.assertEqual(self.positions({"DP-1": (1920, 1080)}, logical), [("DP-1", 0, 0), ("HDMI-1", 0, 1080)])

    def test_a_monitor_touching_a_slid_one_moves_with_it(self):
        logical = [placed(0, 0, "HDMI-1", primary=True), placed(1920, 900, "DP-1"), placed(1920, 1980, "DP-2")]
        self.assertEqual(
            self.positions({"DP-1": (1920, 1080), "DP-2": (1920, 1080)}, logical),
            [("HDMI-1", 0, 0), ("DP-1", 1280, 0), ("DP-2", 1280, 1080)],
        )

    def test_monitors_that_would_overlap_stand_in_a_row_in_the_order_of_their_left_sides(self):
        # DP-1 would move left to 1280 and DP-2 up to 720, overlapping from 1280 to 3200 and 720 to 1080
        logical = [placed(0, 0, "HDMI-1", primary=True), placed(1920, 0, "DP-1"), placed(0, 1080, "DP-2")]
        self.assertEqual(
            self.positions({"DP-1": (1920, 1080), "DP-2": (3840, 1080)}, logical),
            [("HDMI-1", 0, 0), ("DP-1", 5120, 0), ("DP-2", 1280, 0)],
        )

    def test_a_bigger_mode_moves_the_others_as_before(self):
        # HDMI-1 goes from 1280x720 to 1920x1080 here
        monitors = [
            sized_monitor("HDMI-1", ("full", 1920, 1080, False, [1.0]), ("small", 1280, 720, True, [1.0])),
            sized_monitor("DP-1", ("own", 1920, 1080, True, [1.0])),
        ]
        logical = [placed(0, 0, "HDMI-1", primary=True), placed(1280, 200, "DP-1")]
        layout = displays.mutter_layout(monitors, logical, change("HDMI-1", "full"), displays.MUTTER_PHYSICAL_LAYOUT)
        self.assertEqual([(item[0], item[1]) for item in layout], [(0, 0), (1920, 200)])
        self.assertIs(displays.valid(layout_areas(monitors, layout, displays.MUTTER_PHYSICAL_LAYOUT)), True)


class ValidLayoutTest(unittest.TestCase):
    """What Mutter's ApplyMonitorsConfig takes as a layout."""

    def test_monitors_side_by_side_from_the_origin(self):
        self.assertIs(displays.valid([displays.Area(0, 0, 10, 10)]), True)
        self.assertIs(displays.valid([displays.Area(0, 0, 10, 10), displays.Area(10, 5, 10, 10)]), True)

    def test_a_layout_must_start_at_the_origin(self):
        for left, top in ((5, 0), (0, 5), (-5, 0), (0, -5)):
            with self.subTest(left=left, top=top):
                self.assertIs(displays.valid([displays.Area(left, top, 10, 10)]), False)

    def test_no_two_monitors_overlap(self):
        # each touches another along an edge, but the second and third share a square
        areas = [displays.Area(0, 0, 10, 10), displays.Area(10, 0, 10, 10), displays.Area(15, 0, 10, 10), displays.Area(0, 10, 30, 10)]
        self.assertIs(displays.valid(areas), False)

    def test_every_monitor_is_connected_to_the_others(self):
        # a chain is reached one area at a time; in the pairs, the first two and the last two touch,
        # but no edge joins the pairs; the last two areas touch only at a corner
        chain = [displays.Area(0, 0, 10, 10), displays.Area(10, 0, 10, 10), displays.Area(20, 0, 10, 10), displays.Area(30, 0, 10, 10)]
        self.assertIs(displays.valid(chain), True)
        pairs = [displays.Area(0, 0, 10, 10), displays.Area(10, 0, 10, 10), displays.Area(20, 20, 10, 10), displays.Area(30, 20, 10, 10)]
        self.assertIs(displays.valid(pairs), False)
        self.assertIs(displays.valid([displays.Area(0, 0, 10, 10), displays.Area(10, 10, 10, 10)]), False)

    def test_a_row_keeps_the_order_of_the_left_sides(self):
        areas = [displays.Area(50, 0, 10, 10), displays.Area(0, 30, 20, 10), displays.Area(50, 9, 30, 10)]
        self.assertEqual(displays.row(areas), [(20, 0), (0, 0), (30, 0)])


class TouchesTest(unittest.TestCase):
    def test_areas_touch_along_an_edge_not_at_a_corner(self):
        first = displays.Area(0, 0, 10, 10)
        cases = (
            ((10, 0), True),
            ((-10, 0), True),
            ((0, 10), True),
            ((0, -10), True),
            ((10, 5), True),
            ((5, 10), True),
            ((10, 10), False),
            ((-10, -10), False),
            ((10, -10), False),
            ((-10, 10), False),
            ((20, 0), False),
            ((0, 20), False),
            ((10, 20), False),
            ((20, 10), False),
            ((0, 0), False),
        )
        for (left, top), expected in cases:
            with self.subTest(left=left, top=top):
                second = displays.Area(left, top, 10, 10)
                self.assertIs(displays.touches(first, second), expected)
                self.assertIs(displays.touches(second, first), expected)

    def test_spans_overlap_when_they_share_more_than_a_point(self):
        self.assertIs(displays.overlaps(0, 10, 9, 20), True)
        self.assertIs(displays.overlaps(0, 10, 10, 20), False)
        self.assertIs(displays.overlaps(10, 20, 0, 10), False)
        self.assertIs(displays.overlaps(10, 20, 0, 11), True)

    def test_an_area_ends_where_its_size_does(self):
        area = displays.Area(10, 20, 30, 40)
        self.assertEqual((area.right, area.bottom, area.wider, area.taller), (40, 60, 0, 0))


class RunTest(unittest.TestCase):
    def test_returns_stdout(self):
        self.assertEqual(displays.run([sys.executable, "-c", "print('hi')"]), "hi\n")

    def test_failure_says_what_the_command_printed(self):
        script = "import sys; print('Can\\'t open display :0', file=sys.stderr); print('second'); raise SystemExit(1)"
        with self.assertRaisesRegex(displays.DisplayError, r"^\S+ -c: Can't open display :0$"):
            displays.run([sys.executable, "-c", script])

    def test_failure_without_output_gives_the_exit_status(self):
        with self.assertRaisesRegex(displays.DisplayError, r"-c: exit status 3$"):
            displays.run([sys.executable, "-c", "raise SystemExit(3)"])

    def test_failure_with_only_stdout_uses_it(self):
        error = subprocess.CalledProcessError(1, ["xrandr"], output="  stdout line\n", stderr="")
        self.assertEqual(displays.command_message(error), "stdout line")

    def test_a_command_that_does_not_answer_fails(self):
        with mock.patch.object(displays, "COMMAND_TIMEOUT_SECONDS", 0.2):
            with self.assertRaises(displays.DisplayError) as raised:
                displays.run([sys.executable, "-c", "import time; time.sleep(5)"])

        self.assertEqual(str(raised.exception), f"{sys.executable} did not answer in 0.2 seconds")

    def test_a_given_timeout_replaces_the_default(self):
        with self.assertRaises(displays.DisplayError) as raised:
            displays.run([sys.executable, "-c", "import time; time.sleep(5)"], timeout=0.2)

        self.assertEqual(str(raised.exception), f"{sys.executable} did not answer in 0.2 seconds")

    def test_the_environment_reaches_the_command(self):
        script = "import os; print(os.environ.get('QT_QPA_PLATFORM'), os.environ.get('HOME'))"
        self.assertEqual(displays.run([sys.executable, "-c", script], {"QT_QPA_PLATFORM": "wayland"}), "wayland None\n")

        with mock.patch.dict("os.environ", {"QT_QPA_PLATFORM": "xcb"}):
            self.assertEqual(displays.run([sys.executable, "-c", script]).split()[0], "xcb")

    def test_missing_tool(self):
        with self.assertRaisesRegex(displays.DisplayError, "^no-such-tool-here is not installed$"):
            displays.run(["no-such-tool-here", "--query"])

    def test_a_set_variable_or_an_installed_tool_needs_nothing(self):
        with mock.patch.dict("os.environ", {"DISPLAY": ":0"}), mock.patch.object(displays.shutil, "which", return_value="/usr/bin/xrandr"):
            self.assertEqual(displays.missing_variable("DISPLAY"), "")
            self.assertEqual(displays.missing_tool("xrandr"), "")

    def test_display_error_is_a_runtime_error(self):
        self.assertTrue(issubclass(displays.DisplayError, RuntimeError))


class CommandBackendsTest(unittest.TestCase):
    def check_requirement(self, backend_class, environment, tool):
        variable = next(iter(environment), None)
        cases = [
            (environment, f"/usr/bin/{tool}", ""),
            (environment, None, f"{tool} is not installed"),
        ]
        if variable:
            cases.append(({}, f"/usr/bin/{tool}", f"{variable} is not set"))

        for environment, which, expected in cases:
            with self.subTest(backend_class=backend_class.name, environment=environment, which=which):
                with mock.patch.dict("os.environ", environment, clear=True), mock.patch("shutil.which", return_value=which):
                    self.assertEqual(backend_class.requirement(), expected)

    def test_requirements(self):
        self.check_requirement(displays.XrandrBackend, {"DISPLAY": ":0"}, "xrandr")
        self.check_requirement(displays.WlrBackend, {"WAYLAND_DISPLAY": "wayland-0"}, "wlr-randr")
        fake_processes(self, "kwin_wayland")
        self.check_requirement(displays.KScreenBackend, {}, "kscreen-doctor")
        self.check_requirement(displays.CosmicBackend, {"WAYLAND_DISPLAY": "wayland-1"}, "cosmic-randr")

    def test_cosmic(self):
        backend = displays.CosmicBackend()
        with mock.patch.object(displays, "run", return_value=COSMIC) as run:
            self.assertEqual(backend.connectors(), ["HDMI-A-1", "DP-2"])
            run.assert_called_with(["cosmic-randr", "list", "--kdl"])
            backend.apply(change("HDMI-A-1", "2360x1640@60.010", 1.5))
            run.assert_called_with(
                [
                    "cosmic-randr",
                    "mode",
                    "HDMI-A-1",
                    "2360",
                    "1640",
                    "--refresh",
                    "60.010",
                    "--scale",
                    "1.5",
                ],
                timeout=displays.APPLY_TIMEOUT_SECONDS,
            )

    def test_kscreen_needs_kwin_not_the_kde_desktop_name(self):
        """Over SSH XDG_CURRENT_DESKTOP is not set; KWin's process tells a Plasma session."""
        for processes, expected in ((("kwin_x11",), ""), (("kwin_wayland",), ""), (("xfwm4", "xfsettingsd"), "KWin is not running")):
            with self.subTest(processes=processes):
                fake_processes(self, *processes)
                with mock.patch.dict("os.environ", {"XDG_CURRENT_DESKTOP": "XFCE"}), mock.patch("shutil.which", return_value="/x"):
                    self.assertEqual(displays.KScreenBackend.requirement(), expected)

    def test_xrandr_is_left_out_of_a_wayland_session(self):
        environment = {"DISPLAY": ":0", **live_wayland_session(self)}
        with mock.patch.dict("os.environ", environment, clear=True), mock.patch("shutil.which", return_value="/usr/bin/xrandr"):
            self.assertEqual(displays.XrandrBackend.requirement(), "a Wayland session, where it only reaches XWayland")

    def test_a_wayland_display_nothing_listens_on_is_no_wayland_session(self):
        session = live_wayland_session(self)
        cases = [
            {"DISPLAY": ":0", "XDG_RUNTIME_DIR": session["XDG_RUNTIME_DIR"], "WAYLAND_DISPLAY": "wayland-9"},
            {"DISPLAY": ":0", "WAYLAND_DISPLAY": "wayland-0"},
            {"DISPLAY": ":0", "XDG_RUNTIME_DIR": session["XDG_RUNTIME_DIR"]},
        ]
        for environment in cases:
            with self.subTest(environment=environment), mock.patch.dict("os.environ", environment, clear=True):
                with mock.patch("shutil.which", return_value="/usr/bin/xrandr"):
                    self.assertEqual(displays.XrandrBackend.requirement(), "")

                self.assertIsNone(displays.kscreen_environment())

    def test_xrandr_skips_xwayland_outputs(self):
        text = XRANDR.replace("DP-1 connected", "XWAYLAND0 connected")
        with mock.patch.object(displays, "run", return_value=text):
            self.assertEqual(displays.XrandrBackend().connectors(), ["HDMI-1"])

    def test_xrandr_with_only_xwayland_outputs_fails(self):
        text = "XWAYLAND0 connected 1920x1080+0+0\n   1920x1080     59.96*+\n"
        with mock.patch.object(displays, "run", return_value=text):
            with self.assertRaisesRegex(displays.DisplayError, "^only XWayland outputs, which xrandr cannot change$"):
                displays.XrandrBackend().outputs()

    def test_kscreen_talks_wayland_in_a_wayland_session(self):
        backend = displays.KScreenBackend()
        environment = {**live_wayland_session(self), "HOME": "/home/tester"}
        expected = {**environment, "QT_QPA_PLATFORM": "wayland"}
        with mock.patch.dict("os.environ", environment, clear=True), mock.patch.object(displays, "run", return_value=KSCREEN) as run:
            backend.outputs()
            self.assertEqual(run.call_args.args, (["kscreen-doctor", "-j"], expected))

            backend.apply(change("HDMI-A-1", "2"))
            self.assertEqual(run.call_args.args[1:], (expected, displays.APPLY_TIMEOUT_SECONDS))

    def test_kscreen_keeps_the_environment_outside_wayland(self):
        with mock.patch.dict("os.environ", {"DISPLAY": ":0"}, clear=True):
            self.assertIsNone(displays.kscreen_environment())

    def test_xrandr_without_outputs_is_empty(self):
        with mock.patch.object(displays, "run", return_value=""):
            self.assertEqual(displays.XrandrBackend().outputs(), {})

    def test_xrandr_gives_the_modes_of_an_unknown_connection_to_no_output(self):
        text = "HDMI-1 connected 1920x1080+0+0\n   1920x1080     60.00*+\nVGA-1 unknown connection\n   1024x768      60.00\n"
        self.assertEqual(list(displays.parse_xrandr(text)), ["HDMI-1"])
        self.assertEqual([mode.id for mode in displays.parse_xrandr(text)["HDMI-1"]], ["1920x1080@60.00"])

    def test_xrandr_keeps_an_unknown_connection_that_shows_a_mode_after_the_connected_ones(self):
        text = "VGA-1 unknown connection 1024x768+0+0\n   1024x768      60.00*+\nVGA-2 unknown connection\n   800x600      60.00\nHDMI-1 connected\n   1920x1080     60.00\n"
        outputs = displays.parse_xrandr(text)
        self.assertEqual(list(outputs), ["HDMI-1", "VGA-1"])
        self.assertEqual([mode.id for mode in outputs["VGA-1"]], ["1024x768@60.00"])

    def test_xrandr_mode_line_lays_out_the_timing_as_the_edid(self):
        timing = edid.Timing(3440, 1440, 319750, 3600, 1481)
        self.assertEqual(
            displays.xrandr_mode_line(timing),
            ["319.75", "3440", "3488", "3520", "3600", "1440", "1443", "1453", "1481", "+hsync", "+vsync"],
        )

    def test_only_xrandr_wlr_randr_and_cinnamon_add_modes(self):
        self.assertTrue(displays.XrandrBackend.adds_modes)
        self.assertTrue(displays.WlrBackend.adds_modes)
        self.assertTrue(displays.CinnamonBackend.adds_modes)
        self.assertFalse(displays.Backend.adds_modes)
        self.assertFalse(displays.KScreenBackend.adds_modes)
        self.assertFalse(displays.CosmicBackend.adds_modes)
        self.assertFalse(displays.MutterBackend.adds_modes)

    def test_wlr_randr_sets_a_custom_mode(self):
        timing = edid.Timing(2560, 1440, 241500, 2720, 1481)
        with mock.patch.object(displays, "run", return_value="") as run:
            displays.WlrBackend().add_mode("Virtual-1", timing)

        run.assert_called_once_with(
            ["wlr-randr", "--output", "Virtual-1", "--custom-mode", "2560x1440@59.951Hz"], timeout=displays.APPLY_TIMEOUT_SECONDS
        )
        self.assertEqual(displays.wlr_custom_mode(edid.Timing(1920, 1080, 148500, 2200, 1125)), "1920x1080@60.000Hz")

    def test_xrandr_adds_a_mode_named_after_its_size(self):
        timing = edid.Timing(3440, 1440, 319750, 3600, 1481)
        with mock.patch.object(displays, "run", return_value="") as run:
            displays.XrandrBackend().add_mode("Virtual-1", timing)

        self.assertEqual(
            run.call_args_list,
            [
                mock.call(["xrandr", "--newmode", "3440x1440", *displays.xrandr_mode_line(timing)]),
                mock.call(["xrandr", "--addmode", "Virtual-1", "3440x1440"]),
            ],
        )

    def test_cinnamon_adds_a_mode_through_xrandr(self):
        """Muffin runs on X11 and lists a mode xrandr adds."""
        fake_gi.install()
        fake_gi.DBusProxy.next = FakeProxy(state=(7, [], [], {}))
        timing = edid.Timing(3440, 1440, 319750, 3600, 1481)
        with mock.patch.object(displays, "run", return_value="") as run:
            displays.CinnamonBackend().add_mode("DUMMY0", timing)

        self.assertEqual(
            run.call_args_list,
            [
                mock.call(["xrandr", "--newmode", "3440x1440", *displays.xrandr_mode_line(timing)]),
                mock.call(["xrandr", "--addmode", "DUMMY0", "3440x1440"]),
            ],
        )

    def test_xrandr_attaches_a_mode_of_that_name_the_session_has(self):
        timing = edid.Timing(3440, 1440, 319750, 3600, 1481)
        refused = [displays.DisplayError("xrandr --newmode: BadName"), ""]
        with mock.patch.object(displays, "run", side_effect=refused) as run:
            displays.XrandrBackend().add_mode("Virtual-1", timing)

        self.assertEqual(run.call_args_list[-1], mock.call(["xrandr", "--addmode", "Virtual-1", "3440x1440"]))

    def test_xrandr_fails_when_it_cannot_attach_the_mode(self):
        timing = edid.Timing(3440, 1440, 319750, 3600, 1481)
        refused = ["", displays.DisplayError("xrandr --addmode: BadMatch")]
        with mock.patch.object(displays, "run", side_effect=refused):
            with self.assertRaisesRegex(displays.DisplayError, "^xrandr --addmode: BadMatch$"):
                displays.XrandrBackend().add_mode("Virtual-1", timing)

    def test_xrandr_finds_the_virtual_monitor_by_its_edid(self):
        backend = displays.XrandrBackend()
        with mock.patch.object(displays, "run", return_value=XRANDR_AMDGPU_VERBOSE) as run:
            self.assertEqual(backend.edid_connectors(), ["HDMI-A-0"])

        run.assert_called_once_with(["xrandr", "--verbose"])

    def test_kscreen_under_x11_finds_the_virtual_monitor_through_xrandr(self):
        # kwin_x11: kscreen-doctor names the outputs as XRandR does, which amdgpu counts from 0
        with mock.patch.dict("os.environ", {"DISPLAY": ":0"}, clear=True), mock.patch("shutil.which", return_value="/usr/bin/xrandr"):
            with mock.patch.object(displays, "run", return_value=XRANDR_AMDGPU_VERBOSE) as run:
                self.assertEqual(displays.KScreenBackend().edid_connectors(), ["HDMI-A-0"])

        run.assert_called_once_with(["xrandr", "--verbose"])

    def test_kscreen_reads_no_edid_where_xrandr_cannot_run(self):
        cases = [
            ({"DISPLAY": ":0", **live_wayland_session(self)}, "/usr/bin/xrandr"),
            ({}, "/usr/bin/xrandr"),
            ({"DISPLAY": ":0"}, None),
        ]
        for environment, which in cases:
            with self.subTest(environment=environment, which=which):
                with mock.patch.dict("os.environ", environment, clear=True), mock.patch("shutil.which", return_value=which):
                    with mock.patch.object(displays, "run") as run:
                        self.assertEqual(displays.KScreenBackend().edid_connectors(), [])

                run.assert_not_called()

    def test_kscreen_says_when_xrandr_fails_to_read_the_edids(self):
        # virtual_connectors then goes by name
        failure = displays.DisplayError("xrandr --verbose: Can't open display :0")
        with mock.patch.dict("os.environ", {"DISPLAY": ":0"}, clear=True), mock.patch("shutil.which", return_value="/usr/bin/xrandr"):
            with mock.patch.object(displays, "run", side_effect=failure):
                with self.assertRaisesRegex(displays.DisplayError, "^xrandr --verbose: Can't open display :0$"):
                    displays.KScreenBackend().edid_connectors()

    def test_xrandr(self):
        backend = displays.XrandrBackend()
        with mock.patch.object(displays, "run", return_value=XRANDR) as run, mock.patch("shutil.which", return_value=None):
            self.assertEqual(backend.connectors(), ["HDMI-1", "DP-1"])
            self.assertEqual(len(backend.modes("HDMI-1")), 5)
            run.assert_called_with(["xrandr", "--query"])
            backend.apply(change("HDMI-1", "2560x1080@59.98"))
            run.assert_called_with(
                ["xrandr", "--output", "HDMI-1", "--mode", "2560x1080", "--rate", "59.98"], timeout=displays.APPLY_TIMEOUT_SECONDS
            )

    def test_wlr(self):
        backend = displays.WlrBackend()
        with mock.patch.object(displays, "run", return_value=WLR) as run:
            self.assertEqual(backend.connectors(), ["HDMI-A-1", "HEADLESS-1"])
            run.assert_called_with(["wlr-randr"])
            backend.apply(change("HDMI-A-1", "1920x1080@60.000"))
            run.assert_called_with(
                ["wlr-randr", "--output", "HDMI-A-1", "--mode", "1920x1080@60.000Hz", "--scale", "1"],
                timeout=displays.APPLY_TIMEOUT_SECONDS,
            )

    def test_wlr_gives_a_mode_without_refresh_rate_by_its_size(self):
        with mock.patch.object(displays, "run") as run:
            displays.WlrBackend().apply(change("HEADLESS-1", "1280x720@0.000", 2))

        run.assert_called_once_with(
            ["wlr-randr", "--output", "HEADLESS-1", "--mode", "1280x720", "--scale", "2"], timeout=displays.APPLY_TIMEOUT_SECONDS
        )
        self.assertEqual(displays.wlr_mode("1920x1080@59.940"), "1920x1080@59.940Hz")

    def test_kscreen(self):
        backend = displays.KScreenBackend()
        with mock.patch.dict("os.environ", {"DISPLAY": ":0"}, clear=True), mock.patch.object(displays, "run", return_value=KSCREEN) as run:
            self.assertEqual(backend.connectors(), ["HDMI-A-1", "DP-1"])
            run.assert_called_with(["kscreen-doctor", "-j"], None)
            backend.apply(change("HDMI-A-1", "2"))
            run.assert_called_with(
                ["kscreen-doctor", "output.HDMI-A-1.mode.2", "output.HDMI-A-1.scale.1"], None, displays.APPLY_TIMEOUT_SECONDS
            )

    def test_xrandr_sets_xfce_scale_after_the_mode(self):
        fake_processes(self, "xfsettingsd")
        with mock.patch.object(displays, "run") as run, mock.patch("shutil.which", return_value="/usr/bin/xfconf-query"):
            displays.XrandrBackend().apply(change("HDMI-1", "2360x1640@60.01", 1.5))

        self.assertEqual(
            [call.args[0] for call in run.call_args_list],
            [
                ["xrandr", "--output", "HDMI-1", "--mode", "2360x1640", "--rate", "60.01"],
                xfconf_command("/Gdk/WindowScalingFactor", "1"),
                xfconf_command("/Xft/DPI", "144"),
            ],
        )

    def test_wlr_passes_fractional_scale(self):
        with mock.patch.object(displays, "run") as run:
            displays.WlrBackend().apply(change("HDMI-A-1", "2360x1640@60.000", 1.25))

        self.assertEqual(run.call_args.args[0][-2:], ["--scale", "1.25"])

    def test_kscreen_passes_fractional_scale(self):
        with mock.patch.object(displays, "run") as run:
            displays.KScreenBackend().apply(change("HDMI-A-1", "2", 1.5))

        self.assertEqual(run.call_args.args[0][-1], "output.HDMI-A-1.scale.1.5")

    def test_modes_of_unknown_connector_is_empty(self):
        self.assertEqual(FakeBackend({"HDMI-1": []}).modes("DP-9"), [])


class FakeProxy:
    def __init__(self, owner=":1.2", state=None):
        self.owner = owner
        self.state = state
        self.calls = []

    def get_name_owner(self):
        return self.owner

    def call_sync(self, method, arguments, flags, timeout, cancellable):
        self.calls.append((method, arguments, flags, timeout))
        return mock.Mock(unpack=mock.Mock(return_value=self.state))


class MutterBackendTest(unittest.TestCase):
    def setUp(self):
        fake_gi.install()
        self.monitors = [mutter_monitor("HDMI-1", ("a", True, True), ("b", False, False))]
        self.proxy = FakeProxy(state=(7, self.monitors, [logical(0, True, "HDMI-1")], {}))
        fake_gi.DBusProxy.next = self.proxy

    def test_no_requirement_when_mutter_owns_the_name(self):
        self.assertEqual(displays.MutterBackend.requirement(), "")
        bus, flags, information, *names, cancellable = fake_gi.DBusProxy.calls[-1]

        self.assertEqual((bus, flags), ("session", "do-not-auto-start"))
        self.assertEqual(tuple(names), displays.MUTTER)

    def test_not_available_without_owner(self):
        self.proxy.owner = None
        self.assertEqual(displays.MutterBackend.requirement(), "GNOME Shell is not running")

    def test_cinnamon_asks_muffin(self):
        """Muffin has Mutter's DisplayConfig under the name of Cinnamon."""
        self.assertEqual(displays.CinnamonBackend.requirement(), "")
        self.assertEqual(tuple(fake_gi.DBusProxy.calls[-1][3:-1]), displays.MUFFIN)
        self.assertEqual(
            displays.MUFFIN, ("org.cinnamon.Muffin.DisplayConfig", "/org/cinnamon/Muffin/DisplayConfig", "org.cinnamon.Muffin.DisplayConfig")
        )

        backend = displays.CinnamonBackend()
        self.assertIs(backend.proxy, self.proxy)
        self.assertEqual(fake_gi.DBusProxy.calls[-1][1], "none")
        self.assertEqual(tuple(fake_gi.DBusProxy.calls[-1][3:-1]), displays.MUFFIN)

    def test_cinnamon_is_not_available_without_muffin(self):
        self.proxy.owner = None
        self.assertEqual(displays.CinnamonBackend.requirement(), "Cinnamon is not running")

    def test_not_available_when_dbus_fails(self):
        fake_gi.DBusProxy.next = RuntimeError("no bus")
        self.assertEqual(displays.MutterBackend.requirement(), "no session bus (no bus)")

    def test_constructor_starts_the_proxy(self):
        backend = displays.MutterBackend()
        self.assertIs(backend.proxy, self.proxy)
        self.assertEqual(fake_gi.DBusProxy.calls[-1][1], "none")

    def test_outputs(self):
        backend = displays.MutterBackend()
        self.assertEqual([mode.id for mode in backend.modes("HDMI-1")], ["a", "b"])
        self.assertEqual(self.proxy.calls[-1][0], "GetCurrentState")

    def test_finds_the_virtual_monitor_by_the_manufacturer_of_its_edid(self):
        # On X11, Mutter takes the names of the driver: amdgpu's HDMI-A-0 is the kernel's HDMI-A-1
        monitors = [mutter_monitor("DisplayPort-0", ("a", True, True)), mutter_monitor("HDMI-A-0", ("b", True, True))]
        monitors[0] = (("DisplayPort-0", "DEL", "DELL P2419H", "CFV9N88J0KKL"), *monitors[0][1:])
        self.proxy.state = (7, monitors, [], {})

        self.assertEqual(displays.MutterBackend().edid_connectors(), ["HDMI-A-0"])
        self.assertEqual(self.proxy.calls[-1][0], "GetCurrentState")

    def test_calls_wait_without_a_timeout(self):
        backend = displays.MutterBackend()
        backend.outputs()
        backend.apply(change("HDMI-1", "b"))

        self.assertEqual([call[3] for call in self.proxy.calls], [-1, -1, -1])

    def test_apply_lays_out_in_the_layout_mode_of_the_state(self):
        for properties, layout_mode in (({}, displays.MUTTER_PHYSICAL_LAYOUT), ({"layout-mode": 1}, displays.MUTTER_LOGICAL_LAYOUT)):
            with self.subTest(properties=properties):
                self.proxy.state = (7, self.monitors, [logical(0, True, "HDMI-1")], properties)
                with mock.patch.object(displays, "mutter_layout", return_value=[]) as mutter_layout:
                    displays.MutterBackend().apply(change("HDMI-1", "b"))

                mutter_layout.assert_called_once_with(self.monitors, [logical(0, True, "HDMI-1")], change("HDMI-1", "b"), layout_mode)

    def test_apply_gives_every_monitor_the_scale_when_mutter_needs_one_scale(self):
        # Mutter on X11 refuses logical monitors of different scales
        monitors = [sized_monitor("HDMI-1", ("big", 2360, 1640, True, [1.0, 2.0])), sized_monitor("eDP-1", ("panel", 1920, 1080, True, [1.0, 2.0]))]
        logical_monitors = [placed(0, 0, "eDP-1", primary=True), placed(1920, 0, "HDMI-1")]
        for properties, panel_scale in (({"global-scale-required": True}, 2.0), ({"global-scale-required": False}, 1.0), ({}, 1.0)):
            with self.subTest(properties=properties):
                self.proxy.state = (7, monitors, logical_monitors, properties)
                displays.MutterBackend().apply(change("HDMI-1", "big", 2.0))
                layout = self.proxy.calls[-1][1].value[2]

                self.assertEqual(
                    layout,
                    [(0, 0, panel_scale, 0, True, [("eDP-1", "panel", {})]), (1920, 0, 2.0, 0, False, [("HDMI-1", "big", {})])],
                )

    def test_apply_takes_a_scale_every_monitor_supports_when_mutter_needs_one_scale(self):
        # "Scale 2 not valid for resolution 1366x768": the panel takes only 1
        logical_monitors = [placed(0, 0, "eDP-1", primary=True), placed(1366, 0, "HDMI-1")]
        self.proxy.state = (7, laptop_and_virtual(), logical_monitors, {"global-scale-required": True})
        backend = displays.MutterBackend()
        self.assertEqual([mode.scales for mode in backend.modes("HDMI-1")], [(1.0,), (1.0,)])

        backend.apply(change("HDMI-1", "uhd", 2.0))
        layout = self.proxy.calls[-1][1].value[2]
        self.assertEqual(
            layout,
            [(0, 0, 1.0, 0, True, [("eDP-1", "panel", {})]), (1366, 0, 1.0, 0, False, [("HDMI-1", "uhd", {})])],
        )

    def test_uniform_scale_puts_the_scale_on_every_monitor(self):
        layout = [(0, 0, 1.0, 1, True, [("eDP-1", "panel", {})]), (1920, 0, 2.0, 0, False, [("HDMI-1", "big", {})])]
        self.assertEqual(
            displays.uniform_scale(layout, 2.0),
            [(0, 0, 2.0, 1, True, [("eDP-1", "panel", {})]), (1920, 0, 2.0, 0, False, [("HDMI-1", "big", {})])],
        )

    def test_apply_is_temporary(self):
        """The persistent method would make GNOME Shell go back after 20 seconds without an answer."""
        displays.MutterBackend().apply(change("HDMI-1", "b"))
        name, variant, *_others = self.proxy.calls[-1]

        self.assertEqual(name, "ApplyMonitorsConfig")
        self.assertEqual(variant.signature, "(uua(iiduba(ssa{sv}))a{sv})")
        self.assertEqual(variant.value, (7, 1, [(0, 0, 1.0, 0, True, [("HDMI-1", "b", {})])], {}))

    def test_apply_sends_the_properties_of_every_monitor_as_variants(self):
        monitors = [self.monitors[0], with_properties(mutter_monitor("DP-1", ("c", True, False)), HDR_TV)]
        self.proxy.state = (7, monitors, [logical(0, True, "HDMI-1"), logical(1920, False, "DP-1")], {})
        displays.MutterBackend().apply(change("HDMI-1", "b"))
        _name, variant, *_others = self.proxy.calls[-1]

        properties = {"underscanning": fake_gi.Variant("b", True), "color-mode": fake_gi.Variant("u", 1), "rgb-range": fake_gi.Variant("u", 2)}
        self.assertEqual(variant.signature, "(uua(iiduba(ssa{sv}))a{sv})")
        self.assertEqual(
            variant.value,
            (7, 1, [(0, 0, 1.0, 0, True, [("HDMI-1", "b", {})]), (1920, 0, 1.0, 0, False, [("DP-1", "c", properties)])], {}),
        )

    def test_apply_keeps_a_monitor_for_lease_for_lease(self):
        """A VR headset leased through DRM is off and for lease; without monitors-for-lease Mutter takes it back."""
        headset = (("DP-2", "VLV", "Index HMD", "LHR-1"), mutter_monitor("DP-2", ("vr", False, True))[1], {"is-for-lease": True})
        self.proxy.state = (7, [self.monitors[0], headset], [logical(0, True, "HDMI-1")], {})
        displays.MutterBackend().apply(change("HDMI-1", "b"))
        name, variant, *_others = self.proxy.calls[-1]

        self.assertEqual(name, "ApplyMonitorsConfig")
        self.assertEqual(variant.signature, "(uua(iiduba(ssa{sv}))a{sv})")
        self.assertEqual(
            variant.value,
            (7, 1, [(0, 0, 1.0, 0, True, [("HDMI-1", "b", {})])], {"monitors-for-lease": fake_gi.Variant("a(ssss)", [("DP-2", "VLV", "Index HMD", "LHR-1")])}),
        )

    def test_apply_sends_no_monitors_for_lease_without_one(self):
        not_leased = with_properties(mutter_monitor("DP-2", ("c", False, True)), {"is-for-lease": False})
        self.proxy.state = (7, [self.monitors[0], not_leased], [logical(0, True, "HDMI-1")], {})
        displays.MutterBackend().apply(change("HDMI-1", "b"))
        _name, variant, *_others = self.proxy.calls[-1]

        self.assertEqual(variant.value, (7, 1, [(0, 0, 1.0, 0, True, [("HDMI-1", "b", {})])], {}))

    def test_apply_takes_a_monitor_it_turns_on_out_of_the_lease(self):
        """Mutter refuses a monitor that is for lease and shown ("For lease monitor must be explicitly disabled")."""
        headset = with_properties(mutter_monitor("DP-2", ("vr", False, True)), {"is-for-lease": True})
        self.proxy.state = (7, [self.monitors[0], headset], [logical(0, True, "HDMI-1")], {})
        displays.MutterBackend().apply(change("DP-2", "vr"))
        _name, variant, *_others = self.proxy.calls[-1]

        self.assertEqual(variant.value[2], [(0, 0, 1.0, 0, True, [("HDMI-1", "a", {})]), (1920, 0, 1.0, 0, False, [("DP-2", "vr", {})])])
        self.assertEqual(variant.value[3], {})

    def test_monitors_for_lease_are_those_for_lease_and_left_off(self):
        monitors = [
            with_properties(mutter_monitor("DP-1", ("a", False, True)), {"is-for-lease": True}),
            with_properties(mutter_monitor("DP-2", ("b", False, True)), {"is-for-lease": True}),
            with_properties(mutter_monitor("DP-3", ("c", False, True)), {"is-for-lease": False}),
            mutter_monitor("DP-4", ("d", True, True)),
        ]
        layout = [(0, 0, 1.0, 0, True, [("DP-2", "b", {}), ("DP-4", "d", {})])]

        self.assertEqual(displays.monitors_for_lease(monitors, layout), [("DP-1", "VHD", "Virtual", "0")])
        self.assertEqual(displays.global_properties(monitors, layout, {}, fake_gi.Variant), {"monitors-for-lease": fake_gi.Variant("a(ssss)", [("DP-1", "VHD", "Virtual", "0")])})
        self.assertEqual(displays.global_properties(monitors[2:], layout, {}, fake_gi.Variant), {})

    def test_apply_keeps_the_layout_mode_where_mutter_can_change_it(self):
        """Without layout-mode, Mutter on Wayland takes the logical mode, though it may run the physical one from monitors.xml."""
        for layout_mode in (displays.MUTTER_PHYSICAL_LAYOUT, displays.MUTTER_LOGICAL_LAYOUT):
            with self.subTest(layout_mode=layout_mode):
                properties = {"layout-mode": layout_mode, "supports-changing-layout-mode": True}
                self.proxy.state = (7, self.monitors, [logical(0, True, "HDMI-1")], properties)
                displays.MutterBackend().apply(change("HDMI-1", "b"))
                name, variant, *_others = self.proxy.calls[-1]

                self.assertEqual(name, "ApplyMonitorsConfig")
                self.assertEqual(variant.signature, "(uua(iiduba(ssa{sv}))a{sv})")
                self.assertEqual(variant.value, (7, 1, [(0, 0, 1.0, 0, True, [("HDMI-1", "b", {})])], {"layout-mode": fake_gi.Variant("u", layout_mode)}))

    def test_apply_sends_no_layout_mode_where_mutter_cannot_change_it(self):
        """Mutter on X11 reports the physical mode but refuses layout-mode: "Can't set layout mode"."""
        for properties in ({"layout-mode": displays.MUTTER_PHYSICAL_LAYOUT}, {"layout-mode": displays.MUTTER_PHYSICAL_LAYOUT, "supports-changing-layout-mode": False}):
            with self.subTest(properties=properties):
                self.proxy.state = (7, self.monitors, [logical(0, True, "HDMI-1")], properties)
                displays.MutterBackend().apply(change("HDMI-1", "b"))
                _name, variant, *_others = self.proxy.calls[-1]

                self.assertEqual(variant.value, (7, 1, [(0, 0, 1.0, 0, True, [("HDMI-1", "b", {})])], {}))

    def test_apply_sends_the_layout_mode_with_the_monitors_for_lease(self):
        headset = (("DP-2", "VLV", "Index HMD", "LHR-1"), mutter_monitor("DP-2", ("vr", False, True))[1], {"is-for-lease": True})
        properties = {"layout-mode": displays.MUTTER_PHYSICAL_LAYOUT, "supports-changing-layout-mode": True}
        self.proxy.state = (7, [self.monitors[0], headset], [logical(0, True, "HDMI-1")], properties)
        displays.MutterBackend().apply(change("HDMI-1", "b"))
        _name, variant, *_others = self.proxy.calls[-1]

        leased = fake_gi.Variant("a(ssss)", [("DP-2", "VLV", "Index HMD", "LHR-1")])
        self.assertEqual(variant.value, (7, 1, [(0, 0, 1.0, 0, True, [("HDMI-1", "b", {})])], {"monitors-for-lease": leased, "layout-mode": fake_gi.Variant("u", 2)}))


class ProbeBackend(displays.Backend):
    """Backend whose requirement and outputs the test sets on the class."""

    name = "Probe"
    reason = ""
    listed = {"HDMI-1": []}
    error = None

    @classmethod
    def requirement(backend_class):
        return backend_class.reason

    def outputs(self):
        if self.error:
            raise self.error

        return self.listed


def probe_backend(name, reason="", listed=None, error=None):
    attributes = {"name": name, "reason": reason, "error": error}
    if listed is not None:
        attributes["listed"] = listed

    return type(name, (ProbeBackend,), attributes)


class DetectTest(unittest.TestCase):
    def test_first_working_backend_wins(self):
        missing = probe_backend("Missing", reason="tool is not installed")
        broken = probe_backend("Broken", error=displays.DisplayError("xrandr --query: Can't open display"))
        empty = probe_backend("Empty", listed={})
        working = probe_backend("Working")
        later = probe_backend("Later")

        with mock.patch.object(displays, "BACKENDS", (missing, broken, empty, working, later)):
            self.assertIsInstance(displays.detect(), working)

    def test_none_working(self):
        missing = probe_backend("Missing", reason="tool is not installed")
        with mock.patch.object(displays, "BACKENDS", (missing,)):
            self.assertIsNone(displays.detect())

    def test_survey_says_why_each_backend_before_the_working_one_fails(self):
        working = probe_backend("Working")
        backends = (
            probe_backend("Missing", reason="wlr-randr is not installed"),
            probe_backend("Broken", error=RuntimeError("xrandr --query: Can't open display :0")),
            probe_backend("Empty", listed={}),
            working,
            probe_backend("Later", error=AssertionError("probed after the working backend")),
        )
        with mock.patch.object(displays, "BACKENDS", backends):
            backend, reasons = displays.survey()

        self.assertIsInstance(backend, working)
        self.assertEqual(
            reasons,
            [
                ("Missing", "wlr-randr is not installed"),
                ("Broken", "xrandr --query: Can't open display :0"),
                ("Empty", "no connected output"),
            ],
        )

    def test_survey_probes_each_backend_once(self):
        missing = probe_backend("Missing", reason="wlr-randr is not installed")
        with mock.patch.object(displays, "BACKENDS", (missing,)), mock.patch.object(
            displays, "probe", wraps=displays.probe
        ) as probe:
            self.assertEqual(displays.survey(), (None, [("Missing", "wlr-randr is not installed")]))

        probe.assert_called_once_with(missing)

    def test_probe_catches_a_failing_constructor(self):
        class FailingConstructor(ProbeBackend):
            name = "FailingConstructor"

            def __init__(self):
                raise RuntimeError("DBus refused")

        self.assertEqual(displays.probe(FailingConstructor), (None, "DBus refused"))

        backend, reason = displays.probe(probe_backend("Working"))
        self.assertIsInstance(backend, ProbeBackend)
        self.assertIsNone(reason)

    def test_backend_order_prefers_native_tools_and_tries_kscreen_late(self):
        self.assertEqual(
            displays.BACKENDS,
            (
                displays.MutterBackend,
                displays.CinnamonBackend,
                displays.CosmicBackend,
                displays.WlrBackend,
                displays.KScreenBackend,
                displays.XrandrBackend,
            ),
        )


class ConnectorTest(unittest.TestCase):
    def command_line(self, text):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        path = Path(temporary.name) / "cmdline"
        if text is not None:
            path.write_text(text)

        patcher = mock.patch.object(displays, "KERNEL_COMMAND_LINE", path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_reads_connector_from_the_command_line(self):
        self.command_line("root=/dev/mmcblk0p1 drm.edid_firmware=HDMI-A-1:edid/ultrawide.bin video=HDMI-A-1:e\n")
        self.assertEqual(displays.command_line_connector(), "HDMI-A-1")

    def test_command_line_without_edid(self):
        self.command_line("root=/dev/sda1 quiet")
        self.assertIsNone(displays.command_line_connector())

    def test_unreadable_command_line(self):
        self.command_line(None)
        self.assertIsNone(displays.command_line_connector())

    def test_reads_our_entry_among_a_users_own(self):
        # install-edid.sh keeps a user's own entries before ours; the kernel reads the last value
        self.command_line(
            "drm.edid_firmware=HDMI-A-2:edid/old.bin drm.edid_firmware=DP-2:edid/my-monitor.bin,"
            "HDMI-A-1:edid/virtual-monitor.bin,DP-3:edid/other.bin video=HDMI-A-1:e"
        )
        self.assertEqual(displays.command_line_connector(), "HDMI-A-1")

    def test_kernel_keeps_the_last_value(self):
        self.command_line("drm.edid_firmware=HDMI-A-1:edid/virtual-monitor.bin drm.edid_firmware=DP-2:edid/my-monitor.bin")
        self.assertIsNone(displays.command_line_connector())

    def test_an_entry_for_every_output_is_not_ours(self):
        # With no OUTPUT:, the kernel gives the file to every output: no output is the virtual monitor's
        self.command_line("drm.edid_firmware=edid/virtual-monitor.bin")
        self.assertIsNone(displays.command_line_connector())

    def test_a_parameter_ending_in_the_name_is_not_read(self):
        self.command_line("xdrm.edid_firmware=HDMI-A-1:edid/virtual-monitor.bin")
        self.assertIsNone(displays.command_line_connector())

    def test_picks_the_output_with_the_virtual_monitors_edid(self):
        # X11 drivers name outputs otherwise than the kernel: amdgpu and radeon count from 0, intel drops the dash
        self.command_line("drm.edid_firmware=HDMI-A-1:edid/virtual-monitor.bin")
        cases = (
            ({"DisplayPort-0": [], "HDMI-A-0": [], "HDMI-A-1": []}, ["HDMI-A-0"], "HDMI-A-0"),
            ({"DP1": [], "HDMI1": []}, ["HDMI1"], "HDMI1"),
            ({"DP-1": [], "HDMI-1": []}, ["DP-1"], "DP-1"),
        )
        for outputs, edid_connectors, expected in cases:
            with self.subTest(outputs=outputs):
                backend = FakeBackend(outputs)
                backend.edid_connectors = lambda found=edid_connectors: found

                self.assertEqual(displays.pick_connector(backend), expected)
                self.assertEqual(displays.virtual_connectors(backend), edid_connectors)

    def test_xrandr_picks_the_output_with_the_virtual_monitors_edid(self):
        self.command_line("drm.edid_firmware=HDMI-A-1:edid/virtual-monitor.bin")
        listings = {"--query": XRANDR_AMDGPU, "--verbose": XRANDR_AMDGPU_VERBOSE}
        with mock.patch.object(displays, "run", side_effect=lambda command: listings[command[1]]):
            self.assertEqual(displays.pick_connector(displays.XrandrBackend()), "HDMI-A-0")

    def test_kscreen_under_x11_picks_the_output_with_the_virtual_monitors_edid(self):
        # The kernel's HDMI-A-1 is HDMI-A-0 to amdgpu's X11 driver; the name alone would pick HDMI-A-1
        self.command_line("drm.edid_firmware=HDMI-A-1:edid/virtual-monitor.bin")
        names = ("DisplayPort-0", "HDMI-A-1", "HDMI-A-0")
        outputs = [{**json.loads(KSCREEN)["outputs"][0], "name": name} for name in names]
        listings = {"kscreen-doctor": json.dumps({"outputs": outputs}), "xrandr": XRANDR_AMDGPU_VERBOSE}
        with mock.patch.dict("os.environ", {"DISPLAY": ":0"}, clear=True), mock.patch("shutil.which", return_value="/usr/bin/xrandr"):
            with mock.patch.object(displays, "run", side_effect=lambda command, *_options: listings[command[0]]):
                backend = displays.KScreenBackend()
                self.assertEqual(backend.connectors(), list(names))
                self.assertEqual(displays.pick_connector(backend), "HDMI-A-0")

    def test_kscreen_under_x11_leaves_out_an_edid_on_an_output_that_is_off(self):
        # xrandr reads the EDID of HDMI-A-0, which KScreen leaves out: a mode set on it would not turn it on
        self.command_line("drm.edid_firmware=HDMI-A-1:edid/virtual-monitor.bin")
        outputs = [
            {**json.loads(KSCREEN)["outputs"][0], "name": "HDMI-A-0", "enabled": False},
            {**json.loads(KSCREEN)["outputs"][0], "name": "DisplayPort-0"},
        ]
        listings = {"kscreen-doctor": json.dumps({"outputs": outputs}), "xrandr": XRANDR_AMDGPU_VERBOSE}
        with mock.patch.dict("os.environ", {"DISPLAY": ":0"}, clear=True), mock.patch("shutil.which", return_value="/usr/bin/xrandr"):
            with mock.patch.object(displays, "run", side_effect=lambda command, *_options: listings[command[0]]):
                backend = displays.KScreenBackend()
                self.assertEqual(backend.edid_connectors(), ["HDMI-A-0"])
                self.assertEqual(displays.virtual_connectors(backend), [])
                self.assertEqual(displays.pick_connector(backend), "DisplayPort-0")

    def test_keeps_only_the_listed_outputs_with_the_edid(self):
        backend = FakeBackend({"DP-1": [], "HDMI-1": []})
        backend.edid_connectors = lambda: ["HDMI-A-0", "HDMI-1"]

        self.assertEqual(displays.edid_matches(backend), ["HDMI-1"])
        self.assertEqual(displays.pick_connector(backend), "HDMI-1")

    def test_an_edid_that_cannot_be_read_leaves_the_name_matching(self):
        # xrandr --verbose fails with DisplayError, Mutter's DBus with GLib.Error
        self.command_line("drm.edid_firmware=HDMI-A-1:edid/virtual-monitor.bin")
        for failure in (displays.DisplayError("xrandr --verbose: Can't open display :0"), RuntimeError("GDBus.Error: no reply")):
            with self.subTest(failure=failure):
                backend = FakeBackend({"DP-1": [], "HDMI-1": []})
                backend.edid_connectors = mock.Mock(side_effect=failure)

                self.assertEqual(displays.edid_matches(backend), [])
                self.assertEqual(displays.virtual_connectors(backend), ["HDMI-1"])
                self.assertEqual(displays.pick_connector(backend), "HDMI-1")

    def test_xrandr_that_cannot_read_the_edids_picks_by_name(self):
        self.command_line("drm.edid_firmware=DP-1:edid/virtual-monitor.bin")

        def listing(command):
            if command[1] == "--verbose":
                raise displays.DisplayError("xrandr --verbose: Can't open display :0")

            return XRANDR

        with mock.patch.object(displays, "run", side_effect=listing):
            self.assertEqual(displays.pick_connector(displays.XrandrBackend()), "DP-1")

    def test_a_backend_reads_no_edid_unless_it_says_so(self):
        self.assertEqual(FakeBackend({"HDMI-1": []}).edid_connectors(), [])

    def test_without_the_edid_the_name_the_kernel_gives_is_the_virtual_monitors(self):
        self.command_line("drm.edid_firmware=HDMI-A-1:edid/virtual-monitor.bin")
        self.assertEqual(displays.virtual_connectors(FakeBackend({"DP-1": [], "HDMI-1": []})), ["HDMI-1"])
        self.assertEqual(displays.virtual_connectors(FakeBackend({"DP-1": []})), [])

    def test_picks_edid_connector_by_normalized_name(self):
        self.command_line("drm.edid_firmware=HDMI-A-1:edid/ultrawide.bin")
        backend = FakeBackend({"DP-1": [], "HDMI-1": []})
        self.assertEqual(displays.pick_connector(backend), "HDMI-1")

    def test_falls_back_to_first_when_edid_connector_absent(self):
        self.command_line("drm.edid_firmware=HDMI-A-2:edid/ultrawide.bin")
        self.assertEqual(displays.pick_connector(FakeBackend({"DP-1": [], "HDMI-1": []})), "DP-1")

    def test_first_connector_without_edid(self):
        self.command_line("quiet")
        self.assertEqual(displays.pick_connector(FakeBackend({"DP-1": [], "HDMI-1": []})), "DP-1")

    def test_no_connectors(self):
        self.command_line("drm.edid_firmware=HDMI-A-1:edid/ultrawide.bin")
        self.assertIsNone(displays.pick_connector(FakeBackend({})))


class BoundaryTest(unittest.TestCase):
    def test_tablet_height_and_aspect_limits(self):
        self.assertEqual(displays.auto_scale(2360, 1500), 1.5)
        self.assertEqual(displays.auto_scale(2360, 1499), 1.0)
        self.assertEqual(displays.auto_scale(2400, 1500), 1.5)
        self.assertEqual(displays.auto_scale(2401, 1500), 1.0)

    def test_modes_and_changes_are_frozen(self):
        values = (
            (displays.Mode("a", 1, 1, 60.0, False, False), "width"),
            (displays.ModeChange("HDMI-1", "a"), "scale"),
            (displays.Area(1, 2, 3, 4), "wider"),
        )
        for value, field in values:
            with self.subTest(value=value), self.assertRaises(dataclasses.FrozenInstanceError):
                setattr(value, field, 2)

    def test_backend_names(self):
        self.assertEqual(
            [backend_class.name for backend_class in displays.BACKENDS],
            ["GNOME (Mutter)", "Cinnamon (Muffin)", "COSMIC (cosmic-randr)", "Wayland (wlr-randr)", "KDE Plasma (kscreen-doctor)", "X11 (xrandr)"],
        )


if __name__ == "__main__":
    unittest.main()
