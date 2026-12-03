"""Exercise guarded repair against a synthetic disk, never physical hardware."""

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
class RepairTest(unittest.TestCase):
    def run_case(self, lba, apply, fault=None):
        expected = bytes((i * 7) & 255 for i in range(512))
        patched = bytearray(expected)
        if lba == 49:
            patched[32] = ord("M")
        else:
            patched[:16] = bytes.fromhex("cf6aade66aaf066bb1266bb3466bff6f")
        with tempfile.TemporaryDirectory() as t:
            p = Path(t)
            (p / "sector.bin").write_bytes(expected)
            subprocess.run(
                [
                    "nasm",
                    "-f",
                    "bin",
                    f"-DLBA={lba}",
                    f"-DAPPLY={apply}",
                    f'-DEXPECTED="{p}/sector.bin"',
                    "tools/ps2_basic/esdi_repair_sector.asm",
                    "-o",
                    str(p / "payload.bin"),
                ],
                check=True,
            )
            payload = (p / "payload.bin").read_bytes()
        self.assertLessEqual(len(payload), 1024)
        m = uc.Uc(uc.UC_ARCH_X86, uc.UC_MODE_16)
        m.mem_map(0, 0x100000)
        m.mem_write(0xF49, payload)
        m.mem_write(0x105F4, struct.pack("<HH", 0x100, 0xF000))
        m.mem_write(0x4C, struct.pack("<I", 0xDC0004AE))
        m.mem_write(0x1D8, struct.pack("<I", 0xDC0009F4))
        rom = bytearray(8192)
        rom[:3] = b"\x55\xaa\x10"
        rom[16:22] = b"90X897"
        rom[-1] = (-sum(rom)) & 255
        if fault == "guard":
            rom[5] = 1
        m.mem_write(0xDC000, bytes(rom))
        for reg, val in [
            (x.UC_X86_REG_CS, 0x60),
            (x.UC_X86_REG_DS, 0x60),
            (x.UC_X86_REG_SS, 0x60),
            (x.UC_X86_REG_SP, 0xFFF4),
        ]:
            m.reg_write(reg, val)
        disk = bytearray(expected)
        calls = []
        out = bytearray()
        returned = []
        if fault == "mismatch":
            disk[100] ^= 1

        def interrupt(em, num, _):
            self.assertEqual(num, 0x13)
            ax = em.reg_read(x.UC_X86_REG_AX)
            calls.append(ax)
            self.assertIn(ax, [0x0201, 0x0301])
            self.assertEqual(em.reg_read(x.UC_X86_REG_CX), lba % 32 + 1)
            self.assertEqual(em.reg_read(x.UC_X86_REG_DX), ((lba // 32) << 8) | 128)
            self.assertEqual(em.reg_read(x.UC_X86_REG_ES), 0x2000)
            self.assertEqual(em.reg_read(x.UC_X86_REG_BX), 0)
            fail = (fault == "read" and ax == 0x0201) or (
                fault == "write" and ax == 0x0301
            )
            if not fail:
                if ax == 0x0201:
                    em.mem_write(0x20000, bytes(disk))
                else:
                    disk[:] = em.mem_read(0x20000, 512)
                    self.assertEqual(disk, patched)
                    if fault == "verify":
                        disk[100] ^= 1
            em.reg_write(x.UC_X86_REG_AX, 0x2000 if fail else 1)
            flags = em.reg_read(x.UC_X86_REG_EFLAGS)
            em.reg_write(x.UC_X86_REG_EFLAGS, (flags | 1) if fail else (flags & ~1))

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
        m.emu_start(0xF49, 0, count=200000)
        self.assertEqual(returned, [True])
        self.assertEqual(len(out), 520)
        status = {
            None: 0,
            "guard": 1,
            "mismatch": 2,
            "read": 3,
            "write": 4,
            "verify": 5,
        }[fault]
        self.assertEqual(out[:4], b"RP" + bytes([status, apply]))
        if fault in ("guard", "mismatch", "read") or not apply:
            self.assertNotIn(0x0301, calls)
        elif fault is None:
            self.assertEqual(calls, [0x0201, 0x0301, 0x0201])
            self.assertEqual(out[8:], patched)

    def test_repairs_and_dry_runs(self):
        for lba in (38, 46, 49):
            for apply in (0, 1):
                with self.subTest(lba=lba, apply=apply):
                    self.run_case(lba, apply)

    def test_failures_stop_without_retry(self):
        for fault in ("guard", "mismatch", "read", "write", "verify"):
            with self.subTest(fault=fault):
                self.run_case(38, 1, fault)
