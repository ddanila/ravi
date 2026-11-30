"""Real-mode NPX arithmetic/state preservation and injected IRQ0 watchdog tests."""

import math
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

try:
    import unicorn as uc
    from unicorn import x86_const as x86
except ImportError:
    uc = None

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "tools/ps2_basic"))
from run_fpu import decode_clock, decode_test  # noqa: E402


class DecodeTests(unittest.TestCase):
    def setUp(self):
        self.capture = (
            ROOT / "reports/pc004-2026-11-30-fpu-ulsi/arithmetic.bin"
        ).read_bytes()

    def test_live_ulsi_precision_is_reported_separately_from_health(self):
        result = decode_test(self.capture)
        self.assertTrue(result["basic_tests_passed"])
        self.assertTrue(result["full_state_identical"])
        self.assertIn("extended precision in every mode", result["precision_behavior"])

    def test_bad_result_exception_or_restore_is_not_a_pass(self):
        for offset, value in (
            (14, struct.pack("<d", 99)),
            (12, b"\x01\x00"),
            (6, b"\x00"),
        ):
            data = bytearray(self.capture)
            data[offset : offset + len(value)] = value
            self.assertFalse(decode_test(bytes(data))["basic_tests_passed"])
        data = bytearray(self.capture)
        data[218] ^= 1
        self.assertFalse(decode_test(bytes(data))["full_state_identical"])

    def test_differential_clock_decode(self):
        from run_cpu_clock import TICK_HZ

        data = bytearray(302)
        data[:8] = b"FPC1" + bytes([0, 1, 1, 0])
        struct.pack_into("<3H", data, 8, 0x037F, 0, 0)
        struct.pack_into("<6d", data, 14, 0, 1, 0, 1, 0, 1)
        struct.pack_into("<HH", data, 250, 32768, 48)
        n = 32768 * 48
        for i in range(6):
            elapsed = int(n * (19 if i % 2 == 0 else 89) * TICK_HZ / 16e6)
            struct.pack_into("<II", data, 254 + i * 8, 1000, 1000 + elapsed)
        result = decode_clock(bytes(data))
        self.assertTrue(result["basic_tests_passed"])
        self.assertTrue(result["full_state_identical"])
        self.assertLess(abs(result["estimated_mhz"] - 16), 0.2)
        for pair in result["pairs"]:
            low, high = pair["quantization_mhz_bounds"]
            self.assertLess(low, 16)
            self.assertGreater(high, 16)


@unittest.skipUnless(uc and shutil.which("nasm"), "requires unicorn and NASM")
class FpuTests(unittest.TestCase):
    def execute(
        self,
        timeout=False,
        restore_timeout=False,
        cr0=0x10,
        masked=False,
        clock=False,
        stalled=False,
    ):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "p.bin"
            listing = Path(d) / "p.lst"
            subprocess.run(
                [
                    "nasm",
                    "-f",
                    "bin",
                    *(
                        ["-DCLOCK_TEST=1", "-DCLOCK_LOOPS=7", "-DCLOCK_WAIT=200"]
                        if clock
                        else []
                    ),
                    str(ROOT / "tools/ps2_basic/fpu_test.asm"),
                    "-o",
                    str(out),
                    "-l",
                    str(listing),
                ],
                check=True,
            )
            payload = out.read_bytes()
            ticks = int(
                re.search(
                    r"([0-9A-F]{8})\s+\S+\s+ticks: db", listing.read_text()
                ).group(1),
                16,
            )
        self.assertEqual(len(payload), 1024)
        m = uc.Uc(uc.UC_ARCH_X86, uc.UC_MODE_16)
        m.mem_map(0, 0x100000)
        m.mem_write(0x31800, payload)
        m.mem_write(0x9000, struct.pack("<HH", 0x100, 0xF000))
        original_vector = struct.pack("<HH", 0x100, 0xE000)
        m.mem_write(0x20, original_vector)
        m.mem_write(0xE0100, b"\xcf")  # Chained BIOS timer stub returns with IRET.
        # Nonempty original NPX stack and nondefault control mode.
        m.mem_write(0x1000, bytes.fromhex("db e3 d9 e8 d9 eb d9 2e 00 11"))
        m.mem_write(0x1100, struct.pack("<H", 0x077F))
        m.reg_write(x86.UC_X86_REG_CR0, 0x10)
        m.emu_start(0x1000, 0x100A)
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
            EFLAGS=0x602,
        )
        for k, v in regs.items():
            m.reg_write(getattr(x86, "UC_X86_REG_" + k), v)
        m.reg_write(x86.UC_X86_REG_CR0, cr0)
        output = bytearray()
        injections = []
        instructions = 0

        def pin(em, port, size, data):
            self.assertEqual(size, 1)
            self.assertIn(port, (0x21, 0x3FD))
            return int(masked) if port == 0x21 else 0x20

        def pout(em, port, size, value, data):
            self.assertEqual((port, size), (0x3F8, 1))
            output.append(value)

        def write(em, access, address, size, value, data):
            self.assertTrue(
                0x8E00 <= address
                and address + size <= 0x9000
                or 0x31800 <= address
                and address + size <= 0x31C00
                or 0x20 <= address
                and address + size <= 0x24,
                hex(address),
            )

        def code(em, address, size, data):
            nonlocal instructions
            instructions += 1
            if clock and not stalled:
                em.mem_write(0x46C, struct.pack("<I", instructions // 50))
            if address == 0xF0100:
                em.emu_stop()
                return
            opcode = bytes(em.mem_read(address, min(size, 2)))
            inject = (
                timeout
                and not injections
                and opcode == (b"\xd9\xfa" if clock else b"\xd9\xfe")
            )
            inject |= restore_timeout and len(injections) == 1 and opcode == b"\xdd\xa7"
            if inject:
                self.assertTrue(em.reg_read(x86.UC_X86_REG_EFLAGS) & 0x200)
                em.mem_write(0x31800 + ticks, b"\x01")
                off, seg = struct.unpack("<HH", em.mem_read(0x20, 4))
                sp = em.reg_read(x86.UC_X86_REG_SP) - 6
                flags = em.reg_read(x86.UC_X86_REG_EFLAGS)
                em.mem_write(
                    sp, struct.pack("<HHH", address - 0x30000, 0x3000, flags & 0xFFFF)
                )
                em.reg_write(x86.UC_X86_REG_SP, sp)
                em.reg_write(x86.UC_X86_REG_EFLAGS, flags & ~0x300)
                em.reg_write(x86.UC_X86_REG_IP, off)
                injections.append(address)

        m.hook_add(uc.UC_HOOK_INSN, pin, None, 1, 0, x86.UC_X86_INS_IN)
        m.hook_add(uc.UC_HOOK_INSN, pout, None, 1, 0, x86.UC_X86_INS_OUT)
        m.hook_add(uc.UC_HOOK_MEM_WRITE, write)
        m.hook_add(uc.UC_HOOK_CODE, code)
        m.emu_start(0x31800, 0, count=100000)
        self.assertEqual(len(output), 302 if clock else 352)
        self.assertEqual(output[:4], b"FPC1" if clock else b"FPU1")
        self.assertEqual(bytes(m.mem_read(0x20, 4)), original_vector)
        self.assertEqual(m.reg_read(x86.UC_X86_REG_CR0), cr0)
        for k, v in regs.items():
            self.assertEqual(
                m.reg_read(getattr(x86, "UC_X86_REG_" + k)),
                0xF000 if k == "CS" else v + 4 if k == "SP" else v,
                k,
            )
        self.assertEqual(len(injections), 2 if restore_timeout else int(timeout))
        return bytes(output)

    def test_arithmetic_stack_rounding_and_state(self):
        data = self.execute()
        self.assertEqual(data[4:8], bytes([0, 1, 1, 0]))
        self.assertEqual(struct.unpack_from("<HH", data, 8), (0x037F, 0))
        actual = struct.unpack_from("<6d", data, 14)
        for a, b in zip(actual, (10, 4, 21, 7, math.sqrt(2), 0.5)):
            self.assertAlmostEqual(a, b, places=14)
        self.assertEqual(
            struct.unpack_from("<8i", data, 62), (88, 77, 66, 55, 44, 33, 22, 11)
        )
        self.assertEqual(struct.unpack_from("<4i", data, 94), (2, 2, 3, 2))
        # Unicorn updates NPX instruction/data pointers for control opcodes;
        # check the preserved CW/SW/tag and all 80 register bytes here.
        self.assertEqual(data[110:116], data[204:210])
        self.assertEqual(data[124:204], data[218:298])

        self.assertEqual(struct.unpack_from("<3H", data, 298), (0x007F, 0x027F, 0x037F))
        self.assertEqual(
            struct.unpack_from("<6d", data, 304), (0, 0, 2**-24, 0, 2**-24, 2**-53)
        )

    def test_watchdog_recovers_and_restores(self):
        data = self.execute(timeout=True)
        self.assertEqual(data[4:7], bytes([2, 0, 1]))
        # Unicorn updates NPX instruction/data pointers for control opcodes;
        # check the preserved CW/SW/tag and all 80 register bytes here.
        self.assertEqual(data[110:116], data[204:210])
        self.assertEqual(data[124:204], data[218:298])

    def test_second_watchdog_returns_when_restore_stalls(self):
        data = self.execute(timeout=True, restore_timeout=True)
        self.assertEqual(data[4:7], bytes([3, 0, 0]))

    def test_refuses_emulation_task_switch_or_masked_timer(self):
        for cr0, masked in ((0x14, False), (0x18, False), (0x10, True)):
            with self.subTest(cr0=cr0, masked=masked):
                self.assertEqual(
                    self.execute(cr0=cr0, masked=masked)[4:7], bytes([1, 0, 0])
                )

    def test_clock_variant_preserves_state_and_returns_correct_roots(self):
        data = self.execute(clock=True)
        self.assertEqual(data[4:7], bytes([0, 1, 1]))
        self.assertEqual(struct.unpack_from("<6d", data, 14), (0, 1, 0, 1, 0, 1))
        self.assertEqual(data[62:68], data[156:162])
        self.assertEqual(data[76:156], data[170:250])
        for i in range(6):
            start, end = struct.unpack_from("<II", data, 254 + 8 * i)
            self.assertGreater(end, start)

    def test_clock_variant_watchdog_and_stopped_timer_restore(self):
        for timeout, stalled, outcome in ((True, False, 2), (False, True, 4)):
            data = self.execute(clock=True, timeout=timeout, stalled=stalled)
            self.assertEqual(data[4:7], bytes([outcome, 0, 1]))
            self.assertEqual(data[62:68], data[156:162])
            self.assertEqual(data[76:156], data[170:250])
