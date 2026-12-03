"""Read-only payload port/BIOS allowlists, guards and receiver recovery."""

import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

try:
    import unicorn as uc
    from unicorn import x86_const as x86
except ModuleNotFoundError:
    uc = None


class ReadTests(unittest.TestCase):
    @unittest.skipUnless(uc and shutil.which("nasm"), "requires unicorn and NASM")
    def run_payload(
        self,
        source,
        op=0x0800,
        bad_rom=False,
        failing=False,
        tx_timeout=False,
        wrong_vector=False,
    ):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "payload.bin"
            subprocess.run(
                [
                    "nasm",
                    "-f",
                    "bin",
                    f"-DOPERATION={op}",
                    f"tools/ps2_basic/{source}.asm",
                    "-o",
                    str(path),
                ],
                check=True,
            )
            payload = path.read_bytes()
        self.assertLessEqual(len(payload), 1024)
        m = uc.Uc(uc.UC_ARCH_X86, uc.UC_MODE_16)
        m.mem_map(0, 0x100000)
        m.mem_write(0xF49, payload)
        m.mem_write(0x105F4, struct.pack("<HH", 0x100, 0xF000))
        m.mem_write(0x4C, bytes.fromhex("ae0400dc" if not wrong_vector else "59ec00f0"))
        m.mem_write(0x1D8, bytes.fromhex("f40900dc"))
        rom = bytearray(8192)
        rom[:3] = bytes.fromhex("55aa10")
        rom[16:23] = b"90X8972"
        rom[-1] = -sum(rom) & 255
        if bad_rom:
            rom[100] = 1
        m.mem_write(0xDC000, bytes(rom))
        regs = dict(
            CS=0x60,
            DS=0x60,
            ES=0x60,
            SS=0x60,
            SP=0xFFF4,
            AX=0x1234,
            BX=0x5678,
            CX=0xABCD,
            DX=0xDCBA,
            SI=0x123,
            DI=0x456,
            BP=0x789,
            EFLAGS=0x602,
        )
        for key, value in regs.items():
            m.reg_write(getattr(x86, "UC_X86_REG_" + key), value)
        state = {"index": 0x321}
        output, calls, returned = bytearray(), [], []
        contents = bytes((n * 17 + 3) & 255 for n in range(2048))

        def pin(em, port, size, data):
            self.assertEqual(size, 1)
            if port == 0x3FD:
                return 0 if tx_timeout else 0x60
            self.assertEqual(source, "nvram_read")
            if port == 0x74:
                return state["index"] & 255
            if port == 0x75:
                return state["index"] >> 8
            self.assertEqual(port, 0x76)
            self.assertFalse(em.reg_read(x86.UC_X86_REG_EFLAGS) & 0x200)
            return contents[state["index"]]

        def pout(em, port, size, value, data):
            self.assertEqual(size, 1)
            if port == 0x3F8:
                output.append(value)
                self.assertEqual(state["index"], 0x321)
                return
            self.assertEqual(source, "nvram_read")
            self.assertIn(port, (0x74, 0x75))  # never RTC, NMI or data writes
            self.assertFalse(em.reg_read(x86.UC_X86_REG_EFLAGS) & 0x200)
            if port == 0x74:
                state["index"] = (state["index"] & 0xFF00) | value
            else:
                state["index"] = (state["index"] & 255) | value << 8

        def interrupt(em, number, data):
            self.assertEqual(number, 0x13)
            self.assertEqual(em.reg_read(x86.UC_X86_REG_AX), op)
            self.assertEqual(em.reg_read(x86.UC_X86_REG_DX), 0x80)
            self.assertEqual(em.reg_read(x86.UC_X86_REG_ES), 0x2000)
            self.assertEqual(em.reg_read(x86.UC_X86_REG_BX), 0)
            self.assertEqual(em.reg_read(x86.UC_X86_REG_CX), int(op == 0x0201))
            self.assertEqual(bytes(em.mem_read(0x20000, 512)), b"\xa5" * 512)
            calls.append(op)
            em.mem_write(0x20000, bytes(range(256)) * 2)
            em.reg_write(x86.UC_X86_REG_AX, 0x2000 if failing else 0)
            flags = em.reg_read(x86.UC_X86_REG_EFLAGS)
            em.reg_write(x86.UC_X86_REG_EFLAGS, (flags & ~1) | int(failing))
            em.reg_write(x86.UC_X86_REG_DS, 0x4321)
            em.reg_write(x86.UC_X86_REG_ES, 0x1234)

        def code(em, address, size, data):
            if address == 0xF0100:
                returned.append(True)
                em.emu_stop()

        m.hook_add(uc.UC_HOOK_INSN, pin, None, 1, 0, x86.UC_X86_INS_IN)
        m.hook_add(uc.UC_HOOK_INSN, pout, None, 1, 0, x86.UC_X86_INS_OUT)
        m.hook_add(uc.UC_HOOK_INTR, interrupt)
        m.hook_add(uc.UC_HOOK_CODE, code)
        m.emu_start(0xF49, 0, count=1000000)
        self.assertEqual(returned, [True])
        for key, value in regs.items():
            if key == "CS":
                continue
            self.assertEqual(
                m.reg_read(getattr(x86, "UC_X86_REG_" + key)),
                value + 4 if key == "SP" else value,
                key,
            )
        self.assertEqual(state["index"], 0x321)
        if tx_timeout:
            self.assertEqual(calls, [])
            self.assertEqual(output, b"")
        elif source == "nvram_read":
            self.assertEqual(output, b"NVR1" + contents)
        elif bad_rom or wrong_vector:
            self.assertEqual(output, b"NO13")
            self.assertEqual(calls, [])
        else:
            self.assertEqual(calls, [op])
            self.assertEqual(len(output), 538)
            self.assertEqual(output[:4], b"BG" + struct.pack("<H", op))
            self.assertEqual(output[4:8], b"BI01")
            self.assertEqual(output[26:], bytes(range(256)) * 2)
            flags, ax = struct.unpack_from("<HH", output, 12)
            self.assertEqual(flags & 1, failing)
            self.assertEqual(ax, 0x2000 if failing else 0)

    def test_nvram_read_and_restore(self):
        self.run_payload("nvram_read")

    def test_nvram_uart_timeout(self):
        self.run_payload("nvram_read", tx_timeout=True)

    def test_bios_queries_and_sector_read(self):
        for op in (0x0800, 0x1C0A, 0x1C0B, 0x1C0C, 0x0201):
            with self.subTest(op=op):
                self.run_payload("esdi_bios_read", op=op)

    def test_bios_error_returns_without_retry(self):
        self.run_payload("esdi_bios_read", op=0x0201, failing=True)

    def test_bad_rom_refused(self):
        self.run_payload("esdi_bios_read", bad_rom=True)

    def test_wrong_vector_refused(self):
        self.run_payload("esdi_bios_read", wrong_vector=True)

    def test_bios_uart_timeout_withholds_call(self):
        self.run_payload("esdi_bios_read", tx_timeout=True)

    def test_write_and_format_rejected_at_build(self):
        for op in (0x0301, 0x0501, 0x0000):
            with tempfile.TemporaryDirectory() as work:
                result = subprocess.run(
                    [
                        "nasm",
                        "-f",
                        "bin",
                        f"-DOPERATION={op}",
                        "tools/ps2_basic/esdi_bios_read.asm",
                        "-o",
                        str(Path(work) / "p"),
                    ],
                    capture_output=True,
                )
                self.assertNotEqual(result.returncode, 0)
