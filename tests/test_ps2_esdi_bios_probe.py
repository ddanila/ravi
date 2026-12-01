"""DOS comparison must refuse an uninstalled BIOS and issue only read-only queries."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

try:
    import unicorn as uc
    from unicorn import x86_const as x86
except ImportError:
    uc = None


@unittest.skipUnless(uc and shutil.which("nasm"), "requires Unicorn and NASM")
class BiosProbeTests(unittest.TestCase):
    def run_probe(
        self, installed, failing=False, wrong_identity=False, dos_wrapper=False
    ):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "probe.com"
            subprocess.run(
                [
                    "nasm",
                    "-f",
                    "bin",
                    "tools/ps2_basic/esdi_bios_probe.asm",
                    "-o",
                    str(path),
                ],
                check=True,
            )
            payload = path.read_bytes()
        m = uc.Uc(uc.UC_ARCH_X86, uc.UC_MODE_16)
        m.mem_map(0, 0x100000)
        m.mem_write(0x10100, payload)
        for reg in (
            x86.UC_X86_REG_CS,
            x86.UC_X86_REG_DS,
            x86.UC_X86_REG_ES,
            x86.UC_X86_REG_SS,
        ):
            m.reg_write(reg, 0x1000)
        m.reg_write(x86.UC_X86_REG_SP, 0xFFFE)
        m.mem_write(0x4C, bytes.fromhex("ae0400dc" if installed else "59ec00f0"))
        m.mem_write(0x1D8, bytes.fromhex("f40900dc" if installed else "e82600f0"))
        if dos_wrapper:
            m.mem_write(0x4C, bytes.fromhex("0e227000"))
        m.mem_write(0xDC000, bytes.fromhex("55aa10"))
        m.mem_write(0xDC010, b"NOT IBM" if wrong_identity else b"90X8972")
        calls, output, exits = [], bytearray(), []

        def interrupt(em, number, data):
            ax = em.reg_read(x86.UC_X86_REG_AX)
            if number == 0x13:
                self.assertEqual(em.reg_read(x86.UC_X86_REG_DL), 0x80)
                calls.append(ax)
                address = em.reg_read(x86.UC_X86_REG_ES) * 16 + em.reg_read(
                    x86.UC_X86_REG_BX
                )
                em.mem_write(address, b"\x16\x18" * 16)
                em.reg_write(x86.UC_X86_REG_AX, 0x2000 if failing else 0)
                flags = em.reg_read(x86.UC_X86_REG_EFLAGS)
                em.reg_write(x86.UC_X86_REG_EFLAGS, (flags & ~1) | int(failing))
                return
            self.assertEqual(number, 0x21)
            ah = ax >> 8
            if ah == 9:
                address = em.reg_read(x86.UC_X86_REG_DS) * 16 + em.reg_read(
                    x86.UC_X86_REG_DX
                )
                output.extend(bytes(em.mem_read(address, 256)).split(b"$")[0])
            elif ah == 2:
                output.append(em.reg_read(x86.UC_X86_REG_DL))
            elif ah == 0x4C:
                exits.append(ax & 255)
                em.emu_stop()
            else:
                self.fail(f"Unexpected DOS operation {ax:04x}")

        m.hook_add(uc.UC_HOOK_INTR, interrupt)
        m.emu_start(0x10100, 0, count=100000)
        self.assertEqual(exits, [0 if installed and not wrong_identity else 1])
        if installed and not wrong_identity:
            self.assertEqual(calls, [0x0800, 0x1C0C, 0x1C0B, 0x1C0A])
            self.assertEqual(output.count(b"1816"), 64)
            if failing:
                self.assertEqual(output.count(b"2000"), 4)
        else:
            self.assertEqual(calls, [])
            self.assertIn(b"REFUSED", output)

    def test_installed_bios(self):
        self.run_probe(True)

    def test_dos_int13_wrapper_is_accepted(self):
        self.run_probe(True, dos_wrapper=True)

    def test_errors_are_printed_without_recovery_writes(self):
        self.run_probe(True, failing=True)

    def test_system_bios_refused(self):
        self.run_probe(False)

    def test_unrelated_option_rom_refused(self):
        self.run_probe(True, wrong_identity=True)
