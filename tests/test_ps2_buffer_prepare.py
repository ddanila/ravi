"""Verify scratch bounds and register preservation before any buffer DMA test."""

import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

try:
    import unicorn as uc
    from unicorn import x86_const as x86
except ImportError:
    uc = None


@unittest.skipUnless(uc and shutil.which("nasm"), "requires unicorn and NASM")
class BufferPrepareTests(unittest.TestCase):
    def test_patterns_and_return(self):
        for pattern in (0xA500, 0x5A00, None):
            with self.subTest(pattern=pattern), tempfile.TemporaryDirectory() as d:
                path = Path(d) / "payload.bin"
                original = bytes(range(256)) * 2
                saved = Path(d) / "saved.bin"
                saved.write_bytes(original)
                subprocess.run(
                    [
                        "nasm",
                        "-f",
                        "bin",
                        f"-DPATTERN={pattern}"
                        if pattern is not None
                        else f'-DRESTORE_BUFFER="{saved}"',
                        "tools/ps2_basic/buffer_prepare.asm",
                        "-o",
                        str(path),
                    ],
                    check=True,
                )
                payload = path.read_bytes()
            self.assertEqual(len(payload), 1024)
            m = uc.Uc(uc.UC_ARCH_X86, uc.UC_MODE_16)
            m.mem_map(0, 0x100000)
            m.mem_write(0x31800, payload)
            m.mem_write(0x9000, struct.pack("<HH", 0x100, 0x2000))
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
            output = bytearray()

            def pin(em, port, size, data):
                self.assertEqual((port, size), (0x3FD, 1))
                return 0x20

            def pout(em, port, size, value, data):
                self.assertEqual((port, size), (0x3F8, 1))
                output.append(value)

            def write(em, access, address, size, value, data):
                self.assertTrue(
                    0x8F80 <= address
                    and address + size <= 0x9000
                    or 0x20000 <= address
                    and address + size <= 0x20200
                )

            m.hook_add(uc.UC_HOOK_INSN, pin, None, 1, 0, x86.UC_X86_INS_IN)
            m.hook_add(uc.UC_HOOK_INSN, pout, None, 1, 0, x86.UC_X86_INS_OUT)
            m.hook_add(uc.UC_HOOK_MEM_WRITE, write)
            m.hook_add(
                uc.UC_HOOK_CODE,
                lambda em, a, s, d: em.emu_stop() if a == 0x20100 else None,
            )
            m.emu_start(0x31800, 0, count=100000)
            self.assertEqual(output, b"PREP\r\n")
            self.assertEqual(
                bytes(m.mem_read(0x20000, 512)),
                original
                if pattern is None
                else b"".join(struct.pack("<H", pattern + i) for i in range(256)),
            )
            for k, v in regs.items():
                self.assertEqual(
                    m.reg_read(getattr(x86, "UC_X86_REG_" + k)),
                    0x2000 if k == "CS" else v + 4 if k == "SP" else v,
                    k,
                )
