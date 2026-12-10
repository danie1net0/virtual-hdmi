"""
Generates a virtual monitor EDID (256 bytes: base block + CTA-861 extension)
with the requested resolutions, each one on a chosen pixel clock.

The clock matters on some hardware: the Rockchip HDMI (RK3566/RK3568) rejects with NOCLOCK every
mode whose clock its PLL cannot generate exactly. A mode without a clock gets one of SAFE_CLOCKS_MHZ,
standard clocks that this PLL and every PC GPU (Intel, AMD, NVIDIA) generate, so the default EDID
works on any machine.

Usage:
  python3 -m virtual_monitor.edid output.bin 3440x1440@312:60 2560x1080@216:60 ...
    each mode is WIDTHxHEIGHT[@CLOCK_MHZ][:TARGET_HZ] (TARGET_HZ defaults to 60); without
    CLOCK_MHZ it takes the safe clock that gets closest to TARGET_HZ. Each side goes from 64 to 4095
    pixels, and the clock from 25 to 340 MHz, the HDMI 1.4 range
  python3 -m virtual_monitor.edid output.bin 2360x1640 1920x1200:50
  python3 -m virtual_monitor.edid output.bin 3440x1440@312 --vic 16 --vic 4
    adds standard CEA modes by VIC number
"""

import argparse
import math
import re
import sys
from dataclasses import dataclass
from pathlib import Path

# Minimum blanking, CVT reduced blanking style
HORIZONTAL_FRONT_PORCH, HORIZONTAL_SYNC_WIDTH, MINIMUM_HORIZONTAL_BLANKING = 48, 32, 160
VERTICAL_FRONT_PORCH, VERTICAL_SYNC_WIDTH, MINIMUM_VERTICAL_BLANKING = 3, 10, 23

# Physical size of a 34" ultrawide in mm
WIDTH_MM, HEIGHT_MM = 800, 335

# Timing descriptor limits: 12 bits per measure, and the kernel's drm_mode_detailed() skips a mode
# under 64 pixels; the clock is stored in steps of 10 kHz
MINIMUM_PIXELS = 64
MAXIMUM_PIXELS = 4095
CLOCK_STEP_KHZ = 10
SIZE_TOO_SMALL = "Resolution under {minimum} pixels, the smallest the kernel reads: {width}x{height}"

# The clocks a mode may take: HDMI's lowest TMDS clock (i915 drops a mode under it as MODE_CLOCK_LOW),
# and the highest one the HDMI Vendor Specific Data Block can announce (beyond it, a driver such as
# i915 drops the mode)
MINIMUM_CLOCK_KHZ = 25000
MAXIMUM_CLOCK_KHZ = 340000
CLOCK_TOO_LOW = "Clock below {minimum:g} MHz, the lowest HDMI clock: {clock:g}"
CLOCK_TOO_HIGH = "Clock above {maximum:g} MHz, the highest HDMI 1.4 clock: {clock:g}"

# A mode in ASCII digits, WIDTHxHEIGHT[@CLOCK_MHZ][:TARGET_HZ], with a decimal fraction allowed in the
# clock and the rate. int() and float() alone would also take spaces, underscores, signs, exponents and
# other scripts' digits ("2880 x1800", "2_880x1_800", "1920x1080: 60", "@1e2"), which a suggested
# "virtual-monitor --size" command could not pass on. A side has at most 9 digits: int() refuses one of
# thousands, and 9 still give a typo the range error
MODE_PATTERN = re.compile(r"([0-9]{1,9})[xX]([0-9]{1,9})(?:@([0-9]+(?:\.[0-9]+)?))?(?::([0-9]+(?:\.[0-9]+)?))?")

# The HDMI Vendor Specific Data Block announces the highest TMDS clock in steps of 5 MHz: the fastest
# mode's, but no lower than the 165 MHz every HDMI sink takes, so a VIC up to 1080p60 (148.5 MHz)
# stays usable when every mode is slower
TMDS_STEP_KHZ = 5000
MINIMUM_TMDS_KHZ = 165000

# Clocks every HDMI transmitter generates exactly, the RK3566 PLL included; a mode without a clock
# gets one of these
SAFE_CLOCKS_MHZ = (312, 297, 241.5, 216, 200, 148.5, 74.25)

# What the app offers, on safe clocks: three ultrawide modes and the iPad Air 11" screen
DEFAULT_MODES = ("3440x1440@312", "2560x1080@216", "3008x1260@241.5", "2360x1640@297")
DEFAULT_VICS = (16, 4)  # 1080p60 and 720p60
DEFAULT_NAME = "Virtual UW"

# The EDID's layout: a base block and one extension of BLOCK_BYTES each. The base block's descriptors,
# of DESCRIPTOR_BYTES each, start at DESCRIPTORS_OFFSET: the first BASE_TIMINGS are modes, the next one
# the name. The extension says where its own descriptors start in its byte EXTENSION_DESCRIPTORS_BYTE
BLOCK_BYTES = 128
DESCRIPTOR_BYTES = 18
DESCRIPTORS_OFFSET = 54
BASE_TIMINGS = 3
EXTENSION_DESCRIPTORS_BYTE = 2
# The modes an EDID with DEFAULT_VICS holds: BASE_TIMINGS in the base block, 6 in the extension
MAXIMUM_MODES = 9

# Where scripts/install-edid.sh copies the EDID
INSTALLED = Path("/lib/firmware/edid/virtual-monitor.bin")

# Bytes 8 to 11 of every EDID made here, whatever its modes or name: manufacturer "VHD" (three letters
# of 5 bits, A is 1) and product 1. They tell the virtual monitor's output where a driver names it
# otherwise than the kernel, as X11 drivers do (HDMI-A-0 or HDMI1 for the kernel's HDMI-A-1)
MANUFACTURER = "VHD"
IDENTITY = (0x5904).to_bytes(2, "big") + (1).to_bytes(2, "little")
IDENTITY_OFFSET = 8


class EdidError(ValueError):
    """Invalid mode or EDID that does not fit in 256 bytes."""


@dataclass(frozen=True)
class Timing:
    width: int
    height: int
    clock_khz: int
    horizontal_total: int
    vertical_total: int

    @property
    def refresh(self) -> float:
        return self.clock_khz * 1000 / (self.horizontal_total * self.vertical_total)

    def label(self) -> str:
        return f"{self.width}x{self.height} @ {self.clock_khz / 1000:g} MHz = {self.refresh:.2f} Hz"


def _positive(value: float) -> bool:
    return math.isfinite(value) and value > 0


def check_size_and_rate(width: int, height: int, target_hz: float) -> None:
    if min(width, height) < MINIMUM_PIXELS:
        raise EdidError(SIZE_TOO_SMALL.format(minimum=MINIMUM_PIXELS, width=width, height=height))

    if max(width, height) > MAXIMUM_PIXELS:
        raise EdidError(f"Resolution beyond the {MAXIMUM_PIXELS} pixel limit: {width}x{height}")

    if not _positive(target_hz):
        raise EdidError(f"Rate must be positive: {target_hz} Hz")


def clock_in_khz(clock_mhz: float) -> int:
    """The clock in kHz, rounded to the 10 kHz the descriptor stores."""
    if not _positive(clock_mhz):
        raise EdidError(f"Clock must be positive: {clock_mhz} MHz")

    clock_khz = round(clock_mhz * 1000 / CLOCK_STEP_KHZ) * CLOCK_STEP_KHZ
    if clock_khz < MINIMUM_CLOCK_KHZ:
        raise EdidError(CLOCK_TOO_LOW.format(minimum=MINIMUM_CLOCK_KHZ / 1000, clock=clock_mhz))

    if clock_khz > MAXIMUM_CLOCK_KHZ:
        raise EdidError(CLOCK_TOO_HIGH.format(maximum=MAXIMUM_CLOCK_KHZ / 1000, clock=clock_mhz))

    return clock_khz


def build_timing(width: int, height: int, clock_mhz: float, target_hz: float = 60.0) -> Timing:
    """Picks the horizontal and vertical totals to get close to target_hz with the fixed clock."""
    check_size_and_rate(width, height, target_hz)
    clock_khz = clock_in_khz(clock_mhz)

    clock_hz = clock_khz * 1000
    horizontal_total = width + MINIMUM_HORIZONTAL_BLANKING
    vertical_total = max(height + MINIMUM_VERTICAL_BLANKING, round(clock_hz / (horizontal_total * target_hz)))
    if vertical_total - height > MAXIMUM_PIXELS:
        raise EdidError(f"Clock too high for {width}x{height} at {target_hz:g} Hz")

    # Fine line adjustment; the vertical total already absorbed the clock, so the horizontal blanking
    # stays at the minimum (+1 from rounding)
    horizontal_total = max(width + MINIMUM_HORIZONTAL_BLANKING, round(clock_hz / (vertical_total * target_hz)))
    return Timing(width, height, clock_khz, horizontal_total, vertical_total)


def best_safe_timing(width: int, height: int, target_hz: float) -> Timing:
    """The timing on a safe clock whose refresh rate gets closest to target_hz.

    Rates within 0.1 Hz count as a tie, won by the lowest clock: less blanking and HDMI bandwidth.
    """
    check_size_and_rate(width, height, target_hz)

    timings = []
    for clock_mhz in SAFE_CLOCKS_MHZ:
        timings.extend(_fitting_timing(width, height, clock_mhz, target_hz))

    if not timings:
        raise EdidError(f"No safe clock fits {width}x{height} at {target_hz:g} Hz")

    return min(timings, key=lambda timing: (round(abs(timing.refresh - target_hz), 1), timing.clock_khz))


def _fitting_timing(width: int, height: int, clock_mhz: float, target_hz: float) -> list[Timing]:
    """The timing on this clock, or nothing when the mode does not fit it."""
    try:
        return [build_timing(width, height, clock_mhz, target_hz)]
    except EdidError:
        return []


def _invalid_mode(text: str) -> EdidError:
    return EdidError(f"Invalid mode: {text} (use WIDTHxHEIGHT[@MHZ][:HZ])")


def parse_mode(text: str) -> Timing:
    """WIDTHxHEIGHT[@CLOCK_MHZ][:TARGET_HZ], like 3440x1440@312, 2560x1080@216:50 or 2360x1640.

    Without a clock, the mode takes the safe clock that gets closest to the rate.
    """
    match = MODE_PATTERN.fullmatch(text)
    if match is None:
        raise _invalid_mode(text)

    width, height, clock, rate = match.groups()
    target_hz = float(rate or 60)
    if clock is None:
        return best_safe_timing(int(width), int(height), target_hz)

    return build_timing(int(width), int(height), float(clock), target_hz)


def detailed_timing(timing: Timing) -> bytes:
    horizontal_blanking = timing.horizontal_total - timing.width
    vertical_blanking = timing.vertical_total - timing.height
    clock = timing.clock_khz // 10

    dtd = bytearray(18)
    dtd[0], dtd[1] = clock & 0xFF, clock >> 8
    dtd[2], dtd[3] = timing.width & 0xFF, horizontal_blanking & 0xFF
    dtd[4] = (timing.width >> 8) << 4 | horizontal_blanking >> 8
    dtd[5], dtd[6] = timing.height & 0xFF, vertical_blanking & 0xFF
    dtd[7] = (timing.height >> 8) << 4 | vertical_blanking >> 8
    dtd[8], dtd[9] = HORIZONTAL_FRONT_PORCH, HORIZONTAL_SYNC_WIDTH
    dtd[10] = (VERTICAL_FRONT_PORCH & 0xF) << 4 | (VERTICAL_SYNC_WIDTH & 0xF)
    dtd[12], dtd[13] = WIDTH_MM & 0xFF, HEIGHT_MM & 0xFF
    dtd[14] = (WIDTH_MM >> 8) << 4 | HEIGHT_MM >> 8
    dtd[17] = 0x1E  # digital, separate sync, +hsync +vsync

    return bytes(dtd)


def name_descriptor(name: str) -> bytes:
    try:
        text = name.encode("ascii")[:13]
    except UnicodeEncodeError:
        raise EdidError(f"The monitor name must be ASCII: {name}") from None

    if len(text) < 13:
        text += b"\n" + b" " * (12 - len(text))

    return bytes([0, 0, 0, 0xFC, 0]) + text


def checksum(block: bytearray) -> None:
    block[127] = (256 - sum(block[:127]) % 256) % 256


def base_block(descriptors: list[bytes]) -> bytearray:
    block = bytearray(128)
    block[0:8] = b"\x00\xff\xff\xff\xff\xff\xff\x00"
    block[IDENTITY_OFFSET : IDENTITY_OFFSET + len(IDENTITY)] = IDENTITY
    block[16], block[17] = 1, 2024 - 1990  # week, year
    block[18], block[19] = 1, 3  # EDID 1.3
    block[20] = 0x80  # digital input
    block[21], block[22] = WIDTH_MM // 10, HEIGHT_MM // 10
    block[23] = 0x78  # gamma 2.2
    block[24] = 0x06  # sRGB, preferred mode in the first descriptor
    block[25:35] = bytes.fromhex("ee91a3544c99260f5054")  # sRGB colors
    block[38:54] = b"\x01" * 16  # no standard timings

    for position, descriptor in enumerate(descriptors):
        start = DESCRIPTORS_OFFSET + DESCRIPTOR_BYTES * position
        block[start : start + DESCRIPTOR_BYTES] = descriptor

    block[126] = 1  # one extension
    checksum(block)
    return block


def maximum_tmds_field(clock_khz: int) -> int:
    """The Max_TMDS_Clock byte of the HDMI Vendor Specific Data Block for the fastest mode's clock:
    that clock in steps of 5 MHz, rounded up, and no lower than MINIMUM_TMDS_KHZ."""
    return math.ceil(max(clock_khz, MINIMUM_TMDS_KHZ) / TMDS_STEP_KHZ)


def cta_block(vics: list[int], dtds: list[bytes], highest_clock_khz: int) -> bytearray:
    """The CTA-861 extension, whose HDMI block announces highest_clock_khz, the fastest mode's clock:
    a driver such as i915 drops every mode faster than the clock it announces."""
    if len(vics) > 31 or not all(1 <= vic <= 127 for vic in vics):
        raise EdidError("Provide up to 31 VICs, each from 1 to 127")

    data = bytearray()
    if vics:
        data += bytes([0x40 | len(vics)]) + bytes(vics)

    # HDMI Vendor Specific Data Block: address 1.0.0.0, then the maximum TMDS clock
    data += bytes([0x67, 0x03, 0x0C, 0x00, 0x10, 0x00, 0x00, maximum_tmds_field(highest_clock_khz)])

    block = bytearray(128)
    block[0], block[1] = 0x02, 0x03
    block[2] = 4 + len(data)
    block[4 : 4 + len(data)] = data

    offset = 4 + len(data)
    for dtd in dtds:
        if offset + 18 > 127:
            raise EdidError("Too many modes to fit in the EDID")

        block[offset : offset + 18] = dtd
        offset += 18

    checksum(block)
    return block


def build_edid(timings: list[Timing], vics: list[int], name: str = DEFAULT_NAME) -> bytes:
    """The first three modes go in the base block (the first is the preferred one); the rest go in the extension."""
    if not timings:
        raise EdidError("Provide at least one mode")

    dtds = [detailed_timing(timing) for timing in timings]
    base = dtds[:BASE_TIMINGS] + [name_descriptor(name)]
    highest_clock_khz = max(timing.clock_khz for timing in timings)
    return bytes(base_block(base) + cta_block(list(vics), dtds[BASE_TIMINGS:], highest_clock_khz))


def generate(texts: list[str], vics=DEFAULT_VICS, name: str = DEFAULT_NAME) -> tuple[list[Timing], bytes]:
    """Mode strings to (timings, EDID). Raises EdidError if something does not fit."""
    timings = [parse_mode(text) for text in texts]
    return timings, build_edid(timings, vics, name)


def descriptor_timings(descriptor: bytes) -> list[Timing]:
    """The mode of a detailed timing descriptor, as detailed_timing wrote it; none for a descriptor of
    another kind or an empty one, whose clock is 0."""
    clock = descriptor[0] | descriptor[1] << 8
    if clock == 0:
        return []

    width = descriptor[2] | (descriptor[4] >> 4) << 8
    horizontal_blanking = descriptor[3] | (descriptor[4] & 0xF) << 8
    height = descriptor[5] | (descriptor[7] >> 4) << 8
    vertical_blanking = descriptor[6] | (descriptor[7] & 0xF) << 8
    return [Timing(width, height, clock * CLOCK_STEP_KHZ, width + horizontal_blanking, height + vertical_blanking)]


def read_timings(data: bytes) -> list[Timing]:
    """The modes of an EDID made here (build_edid), in its order: the base block's, then the
    extension's. Every descriptor of the extension ends before its checksum, the block's last byte."""
    base = [DESCRIPTORS_OFFSET + DESCRIPTOR_BYTES * position for position in range(BASE_TIMINGS)]
    extension_start = BLOCK_BYTES + data[BLOCK_BYTES + EXTENSION_DESCRIPTORS_BYTE]
    extension = range(extension_start, 2 * BLOCK_BYTES - DESCRIPTOR_BYTES, DESCRIPTOR_BYTES)
    descriptors = [data[offset : offset + DESCRIPTOR_BYTES] for offset in [*base, *extension]]
    return [timing for descriptor in descriptors for timing in descriptor_timings(descriptor)]


def is_virtual_monitor(data: bytes) -> bool:
    """Whether an EDID was made here, and so is the virtual monitor's."""
    return data[IDENTITY_OFFSET : IDENTITY_OFFSET + len(IDENTITY)] == IDENTITY


def is_installed(texts: list[str]) -> bool:
    """Whether the EDID for these modes is the one scripts/install-edid.sh installed."""
    try:
        data = generate(texts)[1]
        return INSTALLED.read_bytes() == data
    except (EdidError, OSError):
        return False


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -m virtual_monitor.edid", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("output", type=Path)
    parser.add_argument("modes", nargs="+", help="WIDTHxHEIGHT[@CLOCK_MHZ][:TARGET_HZ]")
    parser.add_argument("--vic", type=int, action="append", default=[], help="standard CEA mode (VIC)")
    parser.add_argument("--name", default=DEFAULT_NAME)
    return parser


def main(command_line_arguments=None) -> int:
    arguments = build_parser().parse_args(command_line_arguments)

    try:
        timings, data = generate(arguments.modes, arguments.vic, arguments.name)
    except EdidError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    arguments.output.write_bytes(data)
    for timing in timings:
        print(timing.label())

    if arguments.vic:
        print("VICs:", " ".join(str(vic) for vic in arguments.vic))

    return 0


if __name__ == "__main__":
    sys.exit(main())
