import contextlib
import dataclasses
import io
import math
import re
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from virtual_monitor import edid

ROOT = Path(__file__).resolve().parent.parent


def decode_dtd(dtd):
    """Reads back the fields that detailed_timing writes."""
    return {
        "clock_khz": (dtd[0] | dtd[1] << 8) * 10,
        "width": dtd[2] | (dtd[4] >> 4) << 8,
        "horizontal_blanking": dtd[3] | (dtd[4] & 0xF) << 8,
        "height": dtd[5] | (dtd[7] >> 4) << 8,
        "vertical_blanking": dtd[6] | (dtd[7] & 0xF) << 8,
    }


class BuildTimingTest(unittest.TestCase):
    def test_default_modes_land_near_60_hz(self):
        cases = {
            (3440, 1440, 312): (3600, 1463, 59.24),
            (2560, 1080, 216): (2720, 1324, 59.98),
            (3008, 1260, 241.5): (3168, 1283, 59.42),
        }
        for (width, height, clock), (horizontal_total, vertical_total, refresh) in cases.items():
            with self.subTest(mode=f"{width}x{height}@{clock}"):
                timing = edid.build_timing(width, height, clock)
                self.assertEqual((timing.horizontal_total, timing.vertical_total), (horizontal_total, vertical_total))
                self.assertAlmostEqual(timing.refresh, refresh, places=2)
                self.assertEqual(timing.clock_khz, round(clock * 1000))

    def test_low_clock_keeps_minimum_blanking(self):
        timing = edid.build_timing(1920, 1080, 25)
        self.assertEqual(timing.horizontal_total, 1920 + edid.MINIMUM_HORIZONTAL_BLANKING)
        self.assertEqual(timing.vertical_total, 1080 + edid.MINIMUM_VERTICAL_BLANKING)

    def test_spare_clock_goes_to_vertical_blanking(self):
        timing = edid.build_timing(1280, 720, 148.5, 30)
        self.assertGreater(timing.vertical_total, 720 + edid.MINIMUM_VERTICAL_BLANKING)
        self.assertAlmostEqual(timing.refresh, 30, delta=0.1)

    def test_label(self):
        timing = edid.build_timing(3440, 1440, 312)
        self.assertEqual(timing.label(), "3440x1440 @ 312 MHz = 59.24 Hz")

    def test_rejects_sizes_outside_12_bits(self):
        for width, height in ((4096, 1080), (1920, 4096)):
            with self.subTest(size=(width, height)), self.assertRaisesRegex(edid.EdidError, f"^Resolution beyond the 4095 pixel limit: {width}x{height}$"):
                edid.build_timing(width, height, 148.5)

    def test_rejects_sizes_the_kernel_skips(self):
        """drm_mode_detailed() ignores a detailed mode under 64 pixels wide or high."""
        for width, height in ((63, 1080), (1920, 63), (0, 1080), (1920, 0), (-1, 10), (63, 4096)):
            message = f"^Resolution under 64 pixels, the smallest the kernel reads: {width}x{height}$"
            with self.subTest(size=(width, height)), self.assertRaisesRegex(edid.EdidError, message):
                edid.build_timing(width, height, 148.5)

        self.assertEqual(edid.MINIMUM_PIXELS, 64)

    def test_accepts_the_12_bit_limit(self):
        timing = edid.build_timing(4095, 2160, 300, 30)
        self.assertEqual(timing.width, 4095)

    def test_rejects_non_positive_or_non_finite_clock_and_rate(self):
        for clock in (0, -1, math.nan, math.inf):
            with self.subTest(clock=clock), self.assertRaisesRegex(edid.EdidError, f"^Clock must be positive: {clock} MHz$"):
                edid.build_timing(1920, 1080, clock)

        for refresh in (0, math.nan, -60):
            with self.subTest(refresh=refresh), self.assertRaisesRegex(edid.EdidError, "^Rate must be positive: "):
                edid.build_timing(1920, 1080, 148.5, refresh)

    def test_stores_the_clock_in_steps_of_10_khz(self):
        self.assertEqual(edid.build_timing(1920, 1080, 148.506).clock_khz, 148510)
        self.assertEqual(edid.build_timing(1920, 1080, 148.504).clock_khz, 148500)

    def test_rejects_clock_below_the_lowest_hdmi_clock(self):
        """i915 drops a mode under 25 MHz (MODE_CLOCK_LOW), and edid-decode calls one under 10 MHz invalid."""
        self.assertEqual(edid.build_timing(640, 480, 25).clock_khz, 25000)
        self.assertEqual(edid.build_timing(640, 480, 24.995).clock_khz, 25000)
        for clock in (24.994, 24.99, 1, 0.01):
            with self.subTest(clock=clock), self.assertRaisesRegex(edid.EdidError, f"^Clock below 25 MHz, the lowest HDMI clock: {clock:g}$"):
                edid.build_timing(640, 480, clock)

        with self.assertRaisesRegex(edid.EdidError, "^Clock below 25 MHz, the lowest HDMI clock: 1$"):
            edid.parse_mode("640x480@1")

    def test_rejects_clock_above_what_the_hdmi_block_announces(self):
        """i915 drops a mode faster than the maximum TMDS clock of the HDMI block, at most 340 MHz."""
        self.assertEqual(edid.build_timing(3840, 2160, 340, 30).clock_khz, 340000)
        self.assertEqual(edid.build_timing(3840, 2160, 340.004, 30).clock_khz, 340000)
        for clock in (340.01, 340.006, 594):
            with self.subTest(clock=clock), self.assertRaisesRegex(edid.EdidError, f"^Clock above 340 MHz, the highest HDMI 1.4 clock: {clock:g}$"):
                edid.build_timing(3840, 2160, clock)

        with self.assertRaisesRegex(edid.EdidError, "^Clock above 340 MHz, the highest HDMI 1.4 clock: 594$"):
            edid.parse_mode("3840x2160@594")

    def test_every_safe_and_default_clock_is_in_range(self):
        for clock in edid.SAFE_CLOCKS_MHZ:
            with self.subTest(clock=clock):
                self.assertEqual(edid.clock_in_khz(clock), round(clock * 1000))

        for text in edid.DEFAULT_MODES:
            with self.subTest(mode=text):
                clock = edid.parse_mode(text).clock_khz
                self.assertTrue(edid.MINIMUM_CLOCK_KHZ <= clock <= edid.MAXIMUM_CLOCK_KHZ)

    def test_rejects_blanking_that_does_not_fit(self):
        with self.assertRaisesRegex(edid.EdidError, "^Clock too high for 640x480 at 1 Hz$"):
            edid.build_timing(640, 480, 340, 1)

    def test_horizontal_blanking_stays_near_minimum(self):
        for clock, refresh in ((74.25, 24), (312, 60), (25, 120), (148.5, 30)):
            with self.subTest(clock=clock, refresh=refresh):
                timing = edid.build_timing(1920, 1080, clock, refresh)
                self.assertLessEqual(timing.horizontal_total - 1920, edid.MINIMUM_HORIZONTAL_BLANKING + 1)


class ParseModeTest(unittest.TestCase):
    def test_default_rate_is_60(self):
        self.assertEqual(edid.parse_mode("2560x1080@216"), edid.build_timing(2560, 1080, 216, 60))

    def test_explicit_rate_and_uppercase_x(self):
        self.assertEqual(edid.parse_mode("2560X1080@216:50"), edid.build_timing(2560, 1080, 216, 50))

    def test_decimal_clock(self):
        self.assertEqual(edid.parse_mode("3008x1260@241.5").clock_khz, 241500)

    def test_malformed_modes(self):
        for text in ("", "abc", "3440x1440@", "3440x1440@x", "1x2x3@100", "3440x1440@312:abc", "ax1@1", "3440x1440:abc"):
            with self.subTest(text=text), self.assertRaisesRegex(edid.EdidError, "Invalid mode"):
                edid.parse_mode(text)

    def test_takes_only_ascii_digits(self):
        """int() and float() also take these, but the --size of a suggested command could not."""
        texts = (
            "2880 x1800",
            "2880x 1800",
            " 2880x1800",
            "2880x1800 ",
            "2880x1800\n",
            "2_880x1_800",
            "+2880x1800",
            "2880x-1800",
            "1920x1080: 60",
            "1920x1080:+60",
            "1920x1080:-60",
            "1920x1080:6e1",
            "1920x1080:inf",
            "1920x1080:nan",
            "1920x1080:",
            "1920x1080:60.",
            "1920x1080:.5",
            "1920x1080@1e2",
            "1920x1080@ 148.5",
            "1920x1080@148.5.1",
            "1920x1080@148,5",
            "1920x1080@:60",
            "1920x1080@148.5:60:60",
            "1920x1080:60@148.5",
            "1920×1080",
            "１９２０x1080",
            "١٩٢٠x1080",
            "1920x1080@١٤٨",
            "1234567890x1080",
            "1920x1234567890",
        )
        for text in texts:
            with self.subTest(text=text), self.assertRaisesRegex(edid.EdidError, f"^Invalid mode: {re.escape(text)} \\(use WIDTHxHEIGHT\\[@MHZ\\]\\[:HZ\\]\\)$"):
                edid.parse_mode(text)

    def test_takes_a_clock_and_a_rate_with_decimals(self):
        self.assertEqual(edid.parse_mode("1920x1080@148.50:59.94"), edid.build_timing(1920, 1080, 148.5, 59.94))
        self.assertEqual(edid.parse_mode("1920x1080:50.0"), edid.best_safe_timing(1920, 1080, 50))

    def test_zero_clock_or_rate_says_it_must_be_positive(self):
        for text, message in (("1920x1080@0", "^Clock must be positive: 0.0 MHz$"), ("1920x1080@0.0:60", "^Clock must be positive: 0.0 MHz$"), ("1920x1080@148.5:0.0", "^Rate must be positive: 0.0 Hz$")):
            with self.subTest(text=text), self.assertRaisesRegex(edid.EdidError, message):
                edid.parse_mode(text)

    def test_range_errors_pass_through(self):
        with self.assertRaisesRegex(edid.EdidError, "Resolution"):
            edid.parse_mode("5000x1080@216")

        with self.assertRaisesRegex(edid.EdidError, "^Resolution beyond the 4095 pixel limit: 123456789x1080$"):
            edid.parse_mode("123456789x1080")

        with self.assertRaisesRegex(edid.EdidError, "^Resolution beyond the 4095 pixel limit: 1920x123456789$"):
            edid.parse_mode("1920x123456789")

    def test_mode_without_clock_takes_a_safe_clock(self):
        self.assertEqual(edid.parse_mode("2360x1640"), edid.build_timing(2360, 1640, 297, 60))

    def test_mode_without_clock_keeps_the_rate(self):
        self.assertEqual(edid.parse_mode("1920x1080:50"), edid.best_safe_timing(1920, 1080, 50))

    def test_mode_without_clock_that_fits_no_clock(self):
        with self.assertRaisesRegex(edid.EdidError, "No safe clock fits 100x100 at 60 Hz"):
            edid.parse_mode("100x100")


class BestSafeTimingTest(unittest.TestCase):
    def test_takes_the_rate_closest_to_the_target(self):
        timing = edid.best_safe_timing(3440, 1440, 60)
        self.assertEqual(timing.clock_khz, 312000)
        self.assertAlmostEqual(timing.refresh, 59.24, places=2)

    def test_lowest_clock_wins_when_rates_tie(self):
        self.assertAlmostEqual(edid.build_timing(1920, 1200, 312).refresh, 60, places=1)
        self.assertEqual(edid.best_safe_timing(1920, 1200, 60).clock_khz, 200000)

    def test_target_rate(self):
        timing = edid.best_safe_timing(1920, 1080, 50)
        self.assertEqual(timing.clock_khz, 148500)
        self.assertAlmostEqual(timing.refresh, 50, places=1)

    def test_only_safe_clocks(self):
        for width, height in ((2360, 1640), (2560, 1600), (1280, 720), (3840, 1600)):
            with self.subTest(width=width, height=height):
                clock_mhz = edid.best_safe_timing(width, height, 60).clock_khz / 1000
                self.assertIn(clock_mhz, edid.SAFE_CLOCKS_MHZ)

    def test_no_clock_fits(self):
        with self.assertRaisesRegex(edid.EdidError, "^No safe clock fits 100x100 at 60 Hz$"):
            edid.best_safe_timing(100, 100, 60)

    def test_says_what_is_wrong_before_trying_the_clocks(self):
        with self.assertRaisesRegex(edid.EdidError, "^Resolution beyond the 4095 pixel limit: 5000x1080$"):
            edid.best_safe_timing(5000, 1080, 60)

        with self.assertRaisesRegex(edid.EdidError, "^Rate must be positive: 0.0 Hz$"):
            edid.parse_mode("1920x1080:0")


class BytesTest(unittest.TestCase):
    def test_detailed_timing_round_trip(self):
        timing = edid.build_timing(3440, 1440, 312)
        dtd = edid.detailed_timing(timing)

        self.assertEqual(len(dtd), 18)
        self.assertEqual(
            decode_dtd(dtd),
            {"clock_khz": 312000, "width": 3440, "horizontal_blanking": 160, "height": 1440, "vertical_blanking": 23},
        )
        self.assertEqual((dtd[8], dtd[9]), (edid.HORIZONTAL_FRONT_PORCH, edid.HORIZONTAL_SYNC_WIDTH))
        self.assertEqual(dtd[10], (edid.VERTICAL_FRONT_PORCH << 4) | edid.VERTICAL_SYNC_WIDTH)
        self.assertEqual(dtd[12] | (dtd[14] >> 4) << 8, edid.WIDTH_MM)
        self.assertEqual(dtd[13] | (dtd[14] & 0xF) << 8, edid.HEIGHT_MM)
        self.assertEqual(dtd[17], 0x1E)

    def test_generate_writes_the_name(self):
        _timings, data = edid.generate(["1920x1080@148.5"], [], "Test")
        self.assertIn(edid.name_descriptor("Test"), data)
        self.assertNotIn(edid.name_descriptor(edid.DEFAULT_NAME), data)

    def test_name_descriptor_pads_short_names(self):
        self.assertEqual(edid.name_descriptor("UW"), b"\x00\x00\x00\xfc\x00UW\n" + b" " * 10)

    def test_name_descriptor_truncates_at_13(self):
        descriptor = edid.name_descriptor("ABCDEFGHIJKLMNOP")
        self.assertEqual(len(descriptor), 18)
        self.assertEqual(descriptor[5:], b"ABCDEFGHIJKLM")

    def test_name_descriptor_exact_13_has_no_newline(self):
        self.assertEqual(edid.name_descriptor("ABCDEFGHIJKLM")[5:], b"ABCDEFGHIJKLM")

    def test_name_descriptor_rejects_non_ascii(self):
        with self.assertRaisesRegex(edid.EdidError, "^The monitor name must be ASCII: Résolution$"):
            edid.name_descriptor("Résolution")

    def test_checksum_makes_block_sum_zero(self):
        block = bytearray(range(128))
        edid.checksum(block)
        self.assertEqual(sum(block) % 256, 0)

    def test_checksum_when_sum_already_zero(self):
        block = bytearray(128)
        edid.checksum(block)
        self.assertEqual(block[127], 0)

    def test_base_block(self):
        descriptor = bytes(range(18))
        block = edid.base_block([descriptor, descriptor])

        self.assertEqual(block[:8], b"\x00\xff\xff\xff\xff\xff\xff\x00")
        self.assertEqual(block[54:72], descriptor)
        self.assertEqual(block[72:90], descriptor)
        self.assertEqual(block[90:108], bytes(18))
        self.assertEqual((block[18], block[19]), (1, 3))
        self.assertEqual(block[126], 1)
        self.assertEqual(sum(block) % 256, 0)

    def test_cta_block_with_vics(self):
        block = edid.cta_block([16, 4], [], 312000)

        self.assertEqual(block[:2], b"\x02\x03")
        self.assertEqual(block[4:7], bytes([0x42, 16, 4]))
        self.assertEqual(block[7:15], bytes([0x67, 0x03, 0x0C, 0x00, 0x10, 0x00, 0x00, 63]))
        self.assertEqual(block[2], 4 + 3 + 8)
        self.assertEqual(sum(block) % 256, 0)

    def test_cta_block_without_vics_starts_with_hdmi_block(self):
        block = edid.cta_block([], [], 340000)
        self.assertEqual(block[4:12], bytes([0x67, 0x03, 0x0C, 0x00, 0x10, 0x00, 0x00, 68]))
        self.assertEqual(block[2], 4 + 8)

    def test_maximum_tmds_field_rounds_the_clock_up_to_5_mhz(self):
        cases = {300000: 60, 300010: 61, 304990: 61, 312000: 63, 340000: 68, 165010: 34}
        for clock_khz, field in cases.items():
            with self.subTest(clock_khz=clock_khz):
                self.assertEqual(edid.maximum_tmds_field(clock_khz), field)

    def test_maximum_tmds_field_is_never_below_165_mhz(self):
        """Every HDMI sink takes 165 MHz, and the VICs of the default EDID (1080p60 at 148.5 MHz) need it."""
        for clock_khz in (25000, 74250, 148500, 164990, 165000):
            with self.subTest(clock_khz=clock_khz):
                self.assertEqual(edid.maximum_tmds_field(clock_khz), 33)

    def test_cta_block_places_dtds_after_data(self):
        dtd = bytes([7] * 18)
        block = edid.cta_block([16], [dtd, dtd], 148500)
        start = 4 + 2 + 8

        self.assertEqual(block[start : start + 36], dtd * 2)

    def test_cta_block_fits_six_dtds_but_not_seven(self):
        dtd = bytes(18)
        edid.cta_block([], [dtd] * 6, 148500)
        with self.assertRaisesRegex(edid.EdidError, "^Too many modes to fit in the EDID$"):
            edid.cta_block([], [dtd] * 7, 148500)

    def test_cta_block_rejects_bad_vics(self):
        for vics in ([0], [128], [16] * 32):
            with self.subTest(vics=vics), self.assertRaisesRegex(edid.EdidError, "^Provide up to 31 VICs, each from 1 to 127$"):
                edid.cta_block(vics, [], 148500)

        self.assertEqual(edid.cta_block([1, 127] + [16] * 29, [], 148500)[4], 0x40 | 31)


class BuildEdidTest(unittest.TestCase):
    def test_needs_a_mode(self):
        with self.assertRaisesRegex(edid.EdidError, "^Provide at least one mode$"):
            edid.build_edid([], [16])

    def test_first_three_modes_in_base_rest_in_extension(self):
        timings = [edid.build_timing(1000 + position, 700, 100) for position in range(5)]
        data = edid.build_edid(timings, [])

        self.assertEqual(len(data), 256)
        self.assertEqual([decode_dtd(data[54 + 18 * position : 72 + 18 * position])["width"] for position in range(3)], [1000, 1001, 1002])
        self.assertEqual(data[108:113], b"\x00\x00\x00\xfc\x00")
        offset = 128 + data[130]
        self.assertEqual(decode_dtd(data[offset : offset + 18])["width"], 1003)
        self.assertEqual(decode_dtd(data[offset + 18 : offset + 36])["width"], 1004)

    def test_single_mode(self):
        data = edid.build_edid([edid.build_timing(1920, 1080, 148.5)], [16])

        self.assertEqual(decode_dtd(data[54:72])["width"], 1920)
        self.assertEqual(data[72:77], b"\x00\x00\x00\xfc\x00")
        self.assertEqual(sum(data[:128]) % 256, 0)
        self.assertEqual(sum(data[128:]) % 256, 0)

    def test_hdmi_block_announces_the_fastest_mode_in_either_block(self):
        """The fastest mode, in the base block or the extension, sets the maximum TMDS clock."""
        cases = {
            (312, 216, 241.5, 297): 63,
            (100, 120, 140, 160, 300): 60,
            (300, 100): 60,
            (74.25,): 33,
        }
        for clocks, field in cases.items():
            with self.subTest(clocks=clocks):
                timings = [edid.build_timing(1000 + position, 700, clock) for position, clock in enumerate(clocks)]
                data = edid.build_edid(timings, [])
                self.assertEqual(data[128 + 4 : 128 + 11], bytes([0x67, 0x03, 0x0C, 0x00, 0x10, 0x00, 0x00]))
                self.assertEqual(data[128 + 11], field)

    def test_generate_reproduces_the_committed_edid(self):
        timings, data = edid.generate(list(edid.DEFAULT_MODES))
        self.assertEqual(data, (ROOT / "edid" / "virtual-monitor.bin").read_bytes())
        self.assertEqual([timing.width for timing in timings], [3440, 2560, 3008, 2360])

    def test_generate_propagates_errors(self):
        with self.assertRaises(edid.EdidError):
            edid.generate([])

        with self.assertRaises(edid.EdidError):
            edid.generate(["invalid"])


class ReadTimingsTest(unittest.TestCase):
    def test_reads_back_the_modes_of_an_edid_made_here_in_order(self):
        timings, data = edid.generate(["2880x1800", *edid.DEFAULT_MODES])

        self.assertEqual(edid.read_timings(data), timings)
        self.assertEqual(len(timings), 5)

    def test_reads_a_single_mode_without_the_name(self):
        timings, data = edid.generate(["1920x1080@148.5"], [])

        self.assertEqual(edid.read_timings(data), timings)

    def test_reads_the_most_modes_an_edid_holds_up_to_the_checksum(self):
        """With six VICs the last descriptor of the extension ends right before its checksum."""
        modes = [f"{1000 + position}x700@{100 + position}" for position in range(edid.MAXIMUM_MODES)]
        timings, data = edid.generate(modes, [16, 4, 1, 2, 3, 5])

        self.assertEqual(128 + data[130] + 18 * 6, 255)
        self.assertEqual(edid.read_timings(data), timings)

    def test_reads_every_bit_of_each_field(self):
        timing = edid.Timing(0xA7E, 0x6B4, 0xF2D0 * 10, 0xA7E + 0x5C3, 0x6B4 + 0x3D2)
        data = edid.build_edid([timing, timing, timing, timing], [16])

        self.assertEqual(edid.read_timings(data), [timing] * 4)

    def test_a_descriptor_of_another_kind_has_no_mode(self):
        self.assertEqual(edid.descriptor_timings(edid.name_descriptor("Virtual UW")), [])
        self.assertEqual(edid.descriptor_timings(bytes(18)), [])

    def test_a_clock_in_either_byte_makes_a_mode(self):
        timing = edid.build_timing(1920, 1080, 148.5)
        dtd = bytearray(edid.detailed_timing(timing))
        for low, high in ((1, 0), (0, 1)):
            dtd[0], dtd[1] = low, high
            with self.subTest(low=low, high=high):
                self.assertEqual(edid.descriptor_timings(bytes(dtd))[0].clock_khz, (low | high << 8) * 10)

    def test_the_layout(self):
        self.assertEqual(
            (edid.BLOCK_BYTES, edid.DESCRIPTOR_BYTES, edid.DESCRIPTORS_OFFSET, edid.BASE_TIMINGS, edid.EXTENSION_DESCRIPTORS_BYTE),
            (128, 18, 54, 3, 2),
        )

    def test_an_edid_with_default_vics_holds_maximum_modes(self):
        timings = [edid.build_timing(1000 + position, 700, 100) for position in range(edid.MAXIMUM_MODES + 1)]
        edid.build_edid(timings[:-1], edid.DEFAULT_VICS)
        with self.assertRaisesRegex(edid.EdidError, "^Too many modes to fit in the EDID$"):
            edid.build_edid(timings, edid.DEFAULT_VICS)


def manufacturer_letters(code):
    """The three letters of an EDID manufacturer code: 5 bits each, A being 1."""
    number = int.from_bytes(code, "big")
    return "".join(chr(64 + (number >> shift & 0x1F)) for shift in (10, 5, 0))


class IdentityTest(unittest.TestCase):
    def test_every_edid_made_here_carries_the_manufacturer_and_product(self):
        # The default one, one of --install-edid --modes, one of --size (its size first), with another name
        edids = (
            edid.generate(list(edid.DEFAULT_MODES))[1],
            edid.generate(["1920x1080@148.5"], [])[1],
            edid.generate(["2880x1800", *edid.DEFAULT_MODES])[1],
            edid.generate(["1280x720"], name="Other")[1],
        )
        for data in edids:
            with self.subTest(data=data[:12].hex()):
                self.assertEqual(data[8:12], edid.IDENTITY)
                self.assertTrue(edid.is_virtual_monitor(data))

    def test_the_identity_is_manufacturer_vhd_and_product_1(self):
        self.assertEqual(edid.IDENTITY, bytes.fromhex("59040100"))
        self.assertEqual(edid.IDENTITY_OFFSET, 8)
        self.assertEqual(manufacturer_letters(edid.IDENTITY[:2]), edid.MANUFACTURER)
        self.assertEqual(edid.MANUFACTURER, "VHD")

    def test_an_edid_of_another_manufacturer_or_product_is_not_ours(self):
        ours = edid.generate(list(edid.DEFAULT_MODES))[1]
        others = (
            bytes.fromhex("00ffffffffffff0010acb5a04c4b4b30"),  # a Dell monitor
            ours[:8] + b"\x59\x05" + ours[10:],  # manufacturer VHE
            ours[:10] + b"\x02\x00" + ours[12:],  # product 2
            ours[:9] + b"\x00" + ours[10:],  # the second byte of the manufacturer
            ours[:11] + b"\x01" + ours[12:],  # the second byte of the product
            ours[:11],
            b"",
        )
        for data in others:
            with self.subTest(data=data[:12].hex()):
                self.assertFalse(edid.is_virtual_monitor(data))


class InstalledPathTest(unittest.TestCase):
    def test_is_where_the_install_script_copies_the_edid(self):
        script = (ROOT / "scripts" / "install-edid.sh").read_text()

        self.assertEqual(edid.INSTALLED, Path("/lib/firmware/edid/virtual-monitor.bin"))
        self.assertIn('EDID_RELATIVE="edid/virtual-monitor.bin"', script)
        self.assertIn('EDID_TARGET="$ROOT/lib/firmware/$EDID_RELATIVE"', script)


class IsInstalledTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.installed = Path(temporary.name) / "virtual-monitor.bin"
        patcher = mock.patch.object(edid, "INSTALLED", self.installed)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_same_modes_are_installed(self):
        self.installed.write_bytes(edid.generate(list(edid.DEFAULT_MODES))[1])

        self.assertTrue(edid.is_installed(list(edid.DEFAULT_MODES)))

    def test_other_modes_are_not_installed(self):
        self.installed.write_bytes(edid.generate(list(edid.DEFAULT_MODES))[1])

        self.assertFalse(edid.is_installed(["1920x1080@148.5"]))

    def test_nothing_installed(self):
        self.assertFalse(edid.is_installed(list(edid.DEFAULT_MODES)))

    def test_invalid_modes_are_not_installed(self):
        self.installed.write_bytes(b"")

        self.assertIs(edid.is_installed([]), False)
        self.assertIs(edid.is_installed(["invalid"]), False)


class MainTest(unittest.TestCase):
    def run_main(self, command_line_arguments):
        standard_output, error_output = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(standard_output), contextlib.redirect_stderr(error_output):
            code = edid.main(command_line_arguments)

        return code, standard_output.getvalue(), error_output.getvalue()

    def test_writes_file_and_lists_modes(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "output.bin"
            code, standard_output, _error_output = self.run_main([str(path), "3440x1440@312", "2560x1080@216", "--vic", "16", "--vic", "4"])
            self.assertEqual(code, 0)
            self.assertEqual(path.read_bytes(), edid.generate(["3440x1440@312", "2560x1080@216"], [16, 4])[1])

        self.assertEqual(
            standard_output.splitlines(),
            ["3440x1440 @ 312 MHz = 59.24 Hz", "2560x1080 @ 216 MHz = 59.98 Hz", "VICs: 16 4"],
        )

    def test_without_vics_prints_no_vic_line(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "output.bin"
            code, standard_output, _error_output = self.run_main([str(path), "1920x1080@148.5", "--name", "Test"])
            written = path.read_bytes()

        self.assertEqual(code, 0)
        self.assertNotIn("VICs", standard_output)
        self.assertEqual(written, edid.generate(["1920x1080@148.5"], [], "Test")[1])

    def test_invalid_mode_returns_1_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "output.bin"
            code, standard_output, error_output = self.run_main([str(path), "invalid"])
            self.assertFalse(path.exists())

        self.assertEqual((code, standard_output), (1, ""))
        self.assertIn("Error: Invalid mode: invalid", error_output)

    def test_missing_modes_is_usage_error(self):
        with self.assertRaises(SystemExit) as raised, contextlib.redirect_stderr(io.StringIO()):
            edid.main(["output.bin"])

        self.assertEqual(raised.exception.code, 2)

    def test_runs_as_module(self):
        with tempfile.TemporaryDirectory() as temporary:
            command_line_arguments = ["edid", str(Path(temporary) / "output.bin"), "1920x1080@148.5"]
            with mock.patch.object(sys, "argv", command_line_arguments), contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(SystemExit) as raised:
                    runpy.run_path(edid.__file__, run_name="__main__")

        self.assertEqual(raised.exception.code, 0)


class BoundaryTest(unittest.TestCase):
    def test_safe_clocks(self):
        self.assertEqual(edid.SAFE_CLOCKS_MHZ, (312, 297, 241.5, 216, 200, 148.5, 74.25))

    def test_timing_is_frozen(self):
        timing = edid.build_timing(1920, 1080, 148.5)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            timing.width = 1

    def test_smallest_and_tallest_sizes_fit(self):
        self.assertEqual(edid.build_timing(64, 64, 25).width, 64)
        self.assertEqual(edid.build_timing(64, 4095, 25, 25).width, 64)
        self.assertEqual(edid.build_timing(1920, edid.MAXIMUM_PIXELS, 312, 30).height, edid.MAXIMUM_PIXELS)
        with self.assertRaisesRegex(edid.EdidError, "pixel limit"):
            edid.build_timing(1920, edid.MAXIMUM_PIXELS + 1, 312, 30)

    def test_vertical_blanking_up_to_the_limit_fits(self):
        # 1840 + 160 = 2000 columns at 10 Hz: 83.9 MHz gives 4195 lines, a blanking of exactly 4095
        timing = edid.build_timing(1840, 100, 83.9, 10)
        self.assertEqual(timing.vertical_total - timing.height, edid.MAXIMUM_PIXELS)
        with self.assertRaisesRegex(edid.EdidError, "too high"):
            edid.build_timing(1840, 100, 83.92, 10)

    def test_fine_adjustment_adds_a_column(self):
        timing = edid.build_timing(1920, 1080, 74.25, 24)
        self.assertEqual((timing.horizontal_total, timing.vertical_total), (2081, 1487))

    def test_large_horizontal_blanking_round_trips(self):
        timing = edid.Timing(1920, 1080, 148500, 1920 + 300, 1125)
        self.assertEqual(decode_dtd(edid.detailed_timing(timing))["horizontal_blanking"], 300)

    def test_six_vics_and_six_modes_fill_the_block(self):
        dtd = bytes(18)
        edid.cta_block([16] * 6, [dtd] * 6, 148500)
        with self.assertRaisesRegex(edid.EdidError, "Too many modes"):
            edid.cta_block([16] * 7, [dtd] * 6, 148500)


if __name__ == "__main__":
    unittest.main()
