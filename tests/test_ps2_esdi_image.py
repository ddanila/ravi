"""Read-only imaging, CHS boundaries, CRC framing and recovery."""

import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

try:
    import unicorn as uc
    from unicorn import x86_const as x
except ModuleNotFoundError:
    uc = None

SOURCE = Path(__file__).resolve().parents[1] / "tools/ps2_basic"
sys.path.insert(0, str(SOURCE))
import image_esdi as host  # noqa: E402


class ImagingTests(unittest.TestCase):
    @unittest.skipUnless(uc and shutil.which("nasm"), "requires unicorn and NASM")
    def run_batch(
        self, lba=0, count=128, bad_rom=False, failure=False, timeout=False, fill=None
    ):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "batch.bin"
            subprocess.run(
                [
                    "nasm",
                    "-f",
                    "bin",
                    f"-DSTART_LBA={lba}",
                    f"-DSECTORS={count}",
                    str(SOURCE / "esdi_image_batch.asm"),
                    "-o",
                    str(path),
                ],
                check=True,
            )
            payload = path.read_bytes()
        self.assertLessEqual(len(payload), 2048)
        m = uc.Uc(uc.UC_ARCH_X86, uc.UC_MODE_16)
        m.mem_map(0, 0x100000)
        m.mem_write(0x24000, payload)
        m.mem_write(0x105F4, struct.pack("<HH", 0x100, 0xF000))
        m.mem_write(0x4C, bytes.fromhex("ae0400dc"))
        m.mem_write(0x1D8, bytes.fromhex("f40900dc"))
        rom = bytearray(8192)
        rom[:3] = bytes.fromhex("55aa10")
        rom[16:23] = b"90X8972"
        rom[-1] = -sum(rom) & 255
        if bad_rom:
            rom[100] = 1
        m.mem_write(0xDC000, bytes(rom))
        regs = dict(
            CS=0x2400,
            DS=0,
            ES=0x5000,
            SS=0x60,
            SP=0xFFF4,
            EAX=0x12345678,
            EBX=0x456789AB,
            ECX=0x1234,
            EDX=0x5678,
            ESI=0x123,
            EDI=0x456,
            EBP=0x789,
            EFLAGS=0x602,
        )
        for k, v in regs.items():
            m.reg_write(getattr(x, "UC_X86_REG_" + k), v)
        output = bytearray()
        calls = []
        returned = []
        expected = bytearray()

        def pin(em, port, size, data):
            self.assertEqual(port, 0x3FD)
            return 0 if timeout else 0x60

        def pout(em, port, size, value, data):
            self.assertEqual(port, 0x3F8)
            output.append(value)

        def intr(em, num, data):
            self.assertEqual(num, 0x13)
            self.assertEqual(em.reg_read(x.UC_X86_REG_AX), 0x0220)
            cx = em.reg_read(x.UC_X86_REG_CX)
            dx = em.reg_read(x.UC_X86_REG_DX)
            actual = ((cx >> 8) * 64 + (dx >> 8)) * 32 + (cx & 63) - 1
            self.assertEqual(actual, lba + len(calls) * 32)
            self.assertEqual(dx & 255, 0x80)
            self.assertEqual(em.reg_read(x.UC_X86_REG_ES), 0x5000)
            offset = em.reg_read(x.UC_X86_REG_BX)
            self.assertEqual(offset, len(calls) * 16384)
            blob = b"".join(
                struct.pack("<I", n) * 128 for n in range(actual, actual + 32)
            )
            if fill is not None:
                blob = bytes([fill]) * 16384
            em.mem_write(0x50000 + offset, blob)
            expected.extend(blob)
            calls.append(actual)
            em.reg_write(x.UC_X86_REG_AX, 0x8000 if failure else 0x20)
            flags = em.reg_read(x.UC_X86_REG_EFLAGS)
            em.reg_write(x.UC_X86_REG_EFLAGS, (flags & ~1) | int(failure))
            em.reg_write(x.UC_X86_REG_DS, 0x4321)
            em.reg_write(x.UC_X86_REG_ES, 0x1234)

        def code(em, address, size, data):
            if address == 0xF0100:
                returned.append(True)
                em.emu_stop()

        m.hook_add(uc.UC_HOOK_INSN, pin, None, 1, 0, x.UC_X86_INS_IN)
        m.hook_add(uc.UC_HOOK_INSN, pout, None, 1, 0, x.UC_X86_INS_OUT)
        m.hook_add(uc.UC_HOOK_INTR, intr)
        m.hook_add(uc.UC_HOOK_CODE, code)
        m.emu_start(0x24000, 0, count=6000000)
        self.assertEqual(returned, [True])
        for k, v in regs.items():
            if k != "CS":
                self.assertEqual(
                    m.reg_read(getattr(x, "UC_X86_REG_" + k)),
                    v + 4 if k == "SP" else v,
                    k,
                )
        if timeout:
            self.assertEqual(output, b"")
            return
        self.assertEqual(len(output), 24 + struct.unpack_from("<I", output, 20)[0])
        self.assertEqual(
            zlib.crc32(host.expand(output[24:], count * 512)),
            struct.unpack_from("<I", output, 16)[0],
        )
        if bad_rom or failure:
            self.assertEqual(len(calls), 0 if bad_rom else 1)
            with self.assertRaises(ValueError):
                host.decode(output, lba, count)
        else:
            self.assertEqual(host.decode(output, lba, count), expected)
            output[-1] ^= 1
            with self.assertRaises(ValueError):
                host.decode(output, lba, count)

    def test_full_batch(self):
        self.run_batch()

    def test_cylinder_crossing(self):
        self.run_batch(2016)

    def test_last_track(self):
        self.run_batch(143328, 32)

    def test_bad_rom(self):
        self.run_batch(count=32, bad_rom=True)

    def test_disk_error_stops(self):
        self.run_batch(failure=True)

    def test_uart_timeout_returns(self):
        self.run_batch(count=32, timeout=True)

    def test_resume_rejects_corruption_and_trims_uncommitted_tail(self):
        import json

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p = root / "disk.img"
            j = root / "batches.jsonl"
            data = bytes(65536)
            p.write_bytes(data + b"uncommitted")
            j.write_text(
                json.dumps(dict(lba=0, sectors=128, sha256=host.sha(data))) + "\n"
            )
            self.assertEqual(host.resume(p, j)[1], 128)
            self.assertEqual(p.stat().st_size, 65536)
            p.write_bytes(b"X" + data[1:])
            with self.assertRaises(ValueError):
                host.resume(p, j)

    def test_long_runs_and_escape(self):
        for fill in (0, 0xF6, 0xFF):
            with self.subTest(fill=fill):
                self.run_batch(fill=fill)
