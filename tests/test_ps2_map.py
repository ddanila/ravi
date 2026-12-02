"""Host-side rejection of maps outside the PC004-qualified layout."""

import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "tools/ps2_basic"))
from run_regions import validate_map  # noqa: E402


class MapValidationTests(unittest.TestCase):
    def snapshot(self):
        data = bytearray(1296)
        data[:16] = b"MAP1" + struct.pack("<6H", 0x60, 0x60, 0x60, 0x60, 0xFFF4, 0x949)
        struct.pack_into("<H", data, 16 + 0x13, 639)
        struct.pack_into("<H", data, 16 + 0x0E, 0x9FC0)
        return data

    def test_known_layout(self):
        self.assertEqual(validate_map(self.snapshot())["conventional_kib"], 639)

    def test_incomplete_snapshot(self):
        with self.assertRaises(ValueError):
            validate_map(self.snapshot()[:-1])

    def test_live_interrupt_target(self):
        data = self.snapshot()
        struct.pack_into("<HH", data, 272 + 4 * 8, 0x100, 0x2000)
        with self.assertRaisesRegex(ValueError, "Interrupt vector"):
            validate_map(data)

    def test_changed_segments(self):
        for offset in (4, 6, 8, 10):
            with self.subTest(offset=offset):
                data = self.snapshot()
                struct.pack_into("<H", data, offset, 0x2000)
                with self.assertRaises(ValueError):
                    validate_map(data)

    def test_register_only_operation_does_not_claim_upper_scratch(self):
        data = self.snapshot()
        struct.pack_into("<HH", data, 272 + 4 * 0xEC, 0xC, 0x86CC)
        validate_map(data, scratch_regions=())
        with self.assertRaisesRegex(ValueError, "Interrupt vector"):
            validate_map(data)
        struct.pack_into("<H", data, 4, 0x2000)
        with self.assertRaises(ValueError):
            validate_map(data, scratch_regions=())

    def test_changed_limits(self):
        for offset in (16 + 0x13, 16 + 0x0E):
            with self.subTest(offset=offset):
                data = self.snapshot()
                struct.pack_into("<H", data, offset, 0)
                with self.assertRaises(ValueError):
                    validate_map(data)

    def test_floppy_session_checks_both_exact_scratch_regions(self):
        scratch = ((0x20000, 0x22400), (0x24000, 0x24400))
        data = self.snapshot()
        # A vector in the untouched gap must not prohibit this operation.
        struct.pack_into("<HH", data, 272 + 4 * 0xFE, 0x321D, 0x2063)
        validate_map(data, scratch_regions=scratch)
        for segment in (0x2000, 0x2400):
            with self.subTest(segment=segment):
                struct.pack_into("<HH", data, 272 + 4 * 8, 0, segment)
                with self.assertRaisesRegex(ValueError, "Interrupt vector"):
                    validate_map(data, scratch_regions=scratch)
