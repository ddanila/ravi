"""Verify clock payload's BIOS calls and return path without hardware."""

import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

try:
    import unicorn as uc
    from unicorn import x86_const as x
except ModuleNotFoundError:
    uc = None


@unittest.skipUnless(uc and shutil.which("nasm"), "requires Unicorn and NASM")
class RtcTest(unittest.TestCase):
    def test_bios_sequence_and_return(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "rtc.bin"
            subprocess.run(
                [
                    "nasm",
                    "-f",
                    "bin",
                    "-DDATE_CX=0x2026",
                    "-DDATE_DX=0x1203",
                    "-DTIME_CX=0x1440",
                    "-DTIME_DX=0x1200",
                    "-DTICKS=123456",
                    "tools/ps2_basic/rtc_set.asm",
                    "-o",
                    str(p),
                ],
                check=True,
            )
            payload = p.read_bytes()
        m = uc.Uc(uc.UC_ARCH_X86, uc.UC_MODE_16)
        m.mem_map(0, 0x100000)
        m.mem_write(0xF49, payload)
        m.mem_write(0x105F4, struct.pack("<HH", 0x100, 0xF000))
        for reg, val in [
            (x.UC_X86_REG_CS, 0x60),
            (x.UC_X86_REG_DS, 0x60),
            (x.UC_X86_REG_SS, 0x60),
            (x.UC_X86_REG_SP, 0xFFF4),
        ]:
            m.reg_write(reg, val)
        calls = []
        out = bytearray()
        returned = []

        def interrupt(em, num, _):
            self.assertEqual(num, 0x1A)
            ah = em.reg_read(x.UC_X86_REG_AH)
            calls.append(
                (ah, em.reg_read(x.UC_X86_REG_CX), em.reg_read(x.UC_X86_REG_DX))
            )
            if ah in (2, 4):
                em.reg_write(x.UC_X86_REG_CX, 0x1440 if ah == 2 else 0x2026)
                em.reg_write(x.UC_X86_REG_DX, 0x1200 if ah == 2 else 0x1203)
                em.reg_write(x.UC_X86_REG_EFLAGS, em.reg_read(x.UC_X86_REG_EFLAGS) & ~1)

        def pin(em, port, size, _):
            self.assertEqual(port, 0x3FD)
            return 0x20

        def pout(em, port, size, val, _):
            self.assertEqual(port, 0x3F8)
            out.append(val)

        def code(em, address, size, _):
            if address == 0xF0100:
                returned.append(True)
                em.emu_stop()

        m.hook_add(uc.UC_HOOK_INTR, interrupt)
        m.hook_add(uc.UC_HOOK_INSN, pin, None, 1, 0, x.UC_X86_INS_IN)
        m.hook_add(uc.UC_HOOK_INSN, pout, None, 1, 0, x.UC_X86_INS_OUT)
        m.hook_add(uc.UC_HOOK_CODE, code)
        m.emu_start(0xF49, 0, count=10000)
        self.assertEqual(
            calls[:3],
            [
                (5, 0x2026, 0x1203),
                (3, 0x1440, 0x1200),
                (1, 123456 >> 16, 123456 & 65535),
            ],
        )
        self.assertEqual([a for a, _, _ in calls], [5, 3, 1, 4, 2])
        self.assertEqual(returned, [True])
        self.assertEqual(out[:4], b"RTC1")
        self.assertEqual(len(out), 16)
        self.assertEqual(struct.unpack("<HH", out[6:10]), (0x2026, 0x1203))
