"""Timing payload boundaries/return, stopped-clock refusal, and estimate decoding."""

import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "tools/ps2_basic"))
from run_cpu_clock import DAY_TICKS, TICK_HZ, decode  # noqa: E402

try:
    import unicorn as uc
    from unicorn import x86_const as x86
except ImportError:
    uc = None


class DecodeTests(unittest.TestCase):
    def packet(self, mhz, start=1000, division=False):
        data = (b"CPU2" if division else b"CPU1") + struct.pack(
            "<BBHH", 0, 6, 65535, 32 if division else 48
        )
        for i in range(6):
            cycles = 65535 * (
                (32 if division else 48) * ((22, 38) if division else (17, 19))[i % 2]
                + (14 if division and i % 2 else 13)
            )
            ticks = int(cycles * TICK_HZ / (mhz * 1e6))
            data += struct.pack("<II", start, (start + ticks) % DAY_TICKS)
        return data

    def test_distinguishes_16_and_20_mhz_even_across_midnight(self):
        for mhz in (16, 20):
            for start in (1000, DAY_TICKS - 30):
                result = decode(self.packet(mhz, start))
                self.assertLess(abs(result["estimated_mhz"] - mhz), 0.2)
                for sample in result["samples"]:
                    low, high = sample["tick_quantization_mhz_bounds"]
                    self.assertLessEqual(low, mhz)
                    self.assertGreaterEqual(high, mhz)

    def test_division_and_disagreement(self):
        result = decode(self.packet(16, division=True))
        self.assertTrue(result["streams_agree"])
        self.assertLess(abs(result["estimated_mhz"] - 16), 0.2)
        a = bytearray(self.packet(16))
        b = self.packet(20)
        for i in (1, 3, 5):
            a[10 + i * 8 : 18 + i * 8] = b[10 + i * 8 : 18 + i * 8]
        self.assertIsNone(decode(bytes(a))["estimated_mhz"])

    def test_rejects_failed_incomplete_or_stopped_capture(self):
        for offset, value in (
            (4, b"\x01"),
            (5, b"\x05"),
            (14, struct.pack("<I", 1000)),
        ):
            data = bytearray(self.packet(16))
            data[offset : offset + len(value)] = value
            with self.assertRaises(ValueError):
                decode(bytes(data))


@unittest.skipUnless(uc and shutil.which("nasm"), "requires Unicorn and NASM")
class PayloadTests(unittest.TestCase):
    def execute(self, stalled=False, masked=False, interrupts=True, division=False):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "p.bin"
            subprocess.run(
                [
                    "nasm",
                    "-f",
                    "bin",
                    "-DLOOPCOUNT=7",
                    f"-DDIVISION={int(division)}",
                    "-DWAITLIMIT=200",
                    str(ROOT / "tools/ps2_basic/cpu_clock.asm"),
                    "-o",
                    str(out),
                ],
                check=True,
            )
            payload = out.read_bytes()
        self.assertEqual(len(payload), 1024)
        if division:
            self.assertIn(b"\xf7\xf6" * 32 + b"\xe2\xbe", payload)
            self.assertIn(b"\x66\xf7\xf6" * 32 + b"\xe2\x9e", payload)
        else:
            self.assertIn(b"\xd4\x0a" * 48 + b"\xe2\x9e", payload)
            self.assertIn(b"\xd5\x0a" * 48 + b"\xe2\x9e", payload)
        m = uc.Uc(uc.UC_ARCH_X86, uc.UC_MODE_16)
        m.mem_map(0, 0x100000)
        m.mem_write(0x31800, payload)
        m.mem_write(0x9000, struct.pack("<HH", 0x100, 0xF000))
        regs = dict(
            CS=0x3000,
            DS=0x4000,
            ES=0x5000,
            SS=0,
            SP=0x9000,
            EAX=0x12345678,
            EBX=0x23456789,
            ECX=0x3456789A,
            EDX=0x456789AB,
            ESI=0x56789ABC,
            EDI=0x6789ABCD,
            EBP=0x789ABCDE,
            EFLAGS=0x602 if interrupts else 0x402,
        )
        for k, v in regs.items():
            m.reg_write(getattr(x86, "UC_X86_REG_" + k), v)
        output = bytearray()
        clocks = 0

        def pin(em, port, size, data):
            self.assertEqual(size, 1)
            self.assertIn(port, (0x21, 0x3FD))
            return int(masked) if port == 0x21 else 0x20

        def pout(em, port, size, value, data):
            self.assertEqual((port, size), (0x3F8, 1))
            output.append(value)

        def write(em, access, address, size, value, data):
            self.assertTrue(
                0x8F80 <= address
                and address + size <= 0x9000
                or 0x31800 <= address
                and address + size <= 0x31C00,
                hex(address),
            )

        def code(em, address, size, data):
            nonlocal clocks
            if address == 0xF0100:
                em.emu_stop()
                return
            clocks += 1
            if not stalled:
                em.mem_write(0x46C, struct.pack("<I", clocks // 50))

        m.hook_add(uc.UC_HOOK_INSN, pin, None, 1, 0, x86.UC_X86_INS_IN)
        m.hook_add(uc.UC_HOOK_INSN, pout, None, 1, 0, x86.UC_X86_INS_OUT)
        m.hook_add(uc.UC_HOOK_MEM_WRITE, write)
        m.hook_add(uc.UC_HOOK_CODE, code)
        m.emu_start(0x31800, 0, count=50000)
        self.assertEqual(len(output), 58)
        for k, v in regs.items():
            self.assertEqual(
                m.reg_read(getattr(x86, "UC_X86_REG_" + k)),
                0xF000 if k == "CS" else v + 4 if k == "SP" else v,
                k,
            )
        return bytes(output)

    def test_complete_register_preserving_measurement(self):
        data = self.execute()
        self.assertEqual(data[:10], b"CPU1" + struct.pack("<BBHH", 0, 6, 7, 48))
        for i in range(6):
            start, end = struct.unpack_from("<II", data, 10 + i * 8)
            self.assertGreater(end, start)

    def test_division_preserves_registers_and_completes(self):
        self.assertEqual(
            self.execute(division=True)[:10],
            b"CPU2" + struct.pack("<BBHH", 0, 6, 7, 32),
        )

    def test_stopped_timer_returns(self):
        self.assertEqual(self.execute(stalled=True)[4:6], b"\x02\x00")

    def test_disabled_interrupts_refused(self):
        self.assertEqual(self.execute(interrupts=False)[4:6], b"\x01\x00")
        self.assertEqual(self.execute(masked=True)[4:6], b"\x01\x00")
