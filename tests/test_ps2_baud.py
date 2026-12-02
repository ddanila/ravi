"""Exercise temporary baud switching, echo, timeout and register restoration."""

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


class BaudTests(unittest.TestCase):
    @unittest.skipUnless(uc and shutil.which("nasm"), "requires unicorn and NASM")
    def emulate(self, timeout=False, divisor=3):
        with tempfile.TemporaryDirectory() as work:
            binary = Path(work) / "test.bin"
            subprocess.run(
                [
                    "nasm",
                    "-f",
                    "bin",
                    f"-DDIVISOR={divisor}",
                    "tools/ps2_basic/baud_test.asm",
                    "-o",
                    str(binary),
                ],
                check=True,
            )
            payload = binary.read_bytes()
        self.assertLessEqual(len(payload), 1024)
        m = uc.Uc(uc.UC_ARCH_X86, uc.UC_MODE_16)
        m.mem_map(0, 0x100000)
        m.mem_write(0xF49, payload)
        m.mem_write(0x105F4, struct.pack("<HH", 0x100, 0xF000))
        regs = dict(
            CS=0x60,
            DS=0x60,
            ES=0x60,
            SS=0x60,
            ESP=0xFFF4,
            EAX=0x12345678,
            EBX=0x23456789,
            ECX=0x3456789A,
            EDX=0x456789AB,
            ESI=0x56789ABC,
            EDI=0x6789ABCD,
            EBP=0x789ABCDE,
            EFLAGS=0x602,
        )
        for name, value in regs.items():
            m.reg_write(getattr(x86, "UC_X86_REG_" + name), value)
        state = dict(lcr=3, divisor=12, received=0, ticks=0)
        output = bytearray()
        divisors = []

        def pin(em, port, size, data):
            if port == 0x3FD:
                return 0x60 | int(not timeout and state["received"] < 4096)
            self.assertEqual(port, 0x3F8)
            value = state["received"] & 255
            state["received"] += 1
            return value

        def pout(em, port, size, value, data):
            if port == 0x3FB:
                state["lcr"] = value
            elif port == 0x3F8:
                if state["lcr"] & 128:
                    state["divisor"] = value
                    divisors.append(value)
                else:
                    output.append(value)
            else:
                self.assertEqual((port, value), (0x3F9, 0))

        def tick(em, access, addr, size, value, data):
            state["ticks"] += 1
            em.mem_write(
                0x46C, struct.pack("<I", state["ticks"] // (1 if timeout else 100))
            )

        m.hook_add(uc.UC_HOOK_INSN, pin, None, 1, 0, x86.UC_X86_INS_IN)
        m.hook_add(uc.UC_HOOK_INSN, pout, None, 1, 0, x86.UC_X86_INS_OUT)
        m.hook_add(uc.UC_HOOK_MEM_READ, tick, None, 0x46C, 0x46F)
        m.emu_start(0xF49, 0xF0100, count=1000000)
        self.assertEqual(m.reg_read(x86.UC_X86_REG_CS), 0xF000)
        for name, value in regs.items():
            if name not in ("CS", "ESP"):
                self.assertEqual(
                    m.reg_read(getattr(x86, "UC_X86_REG_" + name)), value, name
                )
        self.assertEqual(m.reg_read(x86.UC_X86_REG_ESP), 0xFFF8)
        self.assertEqual(divisors, [divisor, 12])
        self.assertEqual(state["lcr"], 3)
        expected = b"BT\0\1" if timeout else bytes(range(256)) * 16 + b"BT\0\0"
        self.assertEqual(output, expected)

    def test_echo_and_restore(self):
        self.emulate()

    def test_timeout_and_restore(self):
        self.emulate(timeout=True)

    def test_higher_speeds(self):
        for divisor in (1, 2):
            for timeout in (False, True):
                with self.subTest(divisor=divisor, timeout=timeout):
                    self.emulate(timeout=timeout, divisor=divisor)
