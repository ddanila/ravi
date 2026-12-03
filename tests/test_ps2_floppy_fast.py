"""Qualify upload commit gating, RAM bounds, fast calls and idle recovery."""

import shutil
import struct
import subprocess
import tempfile
import unittest
from collections import deque
from pathlib import Path

try:
    import unicorn as uc
    from unicorn import x86_const as x86
except ModuleNotFoundError:
    uc = None


class FastFloppyTests(unittest.TestCase):
    @unittest.skipUnless(uc and shutil.which("nasm"), "requires unicorn and NASM")
    def emulate(self, scenario, large=False, no_stage=False):
        with tempfile.TemporaryDirectory() as work:
            binaries = {}
            for name in ("floppy_fast_session", "probe"):
                binary = Path(work) / name
                subprocess.run(
                    [
                        "nasm",
                        "-f",
                        "bin",
                        *(
                            [
                                "-DCODE_BYTES=2048",
                                "-DSTAGE_SEG=0x3000",
                                "-DSTAGE_BYTES=0"
                                if no_stage
                                else "-DSTAGE_BYTES=55296",
                            ]
                            if large
                            else []
                        ),
                        f"tools/ps2_basic/{name}.asm",
                        "-o",
                        str(binary),
                    ],
                    check=True,
                )
                binaries[name] = binary.read_bytes()
        payload = binaries["floppy_fast_session"]
        self.assertLessEqual(len(payload), 1024)
        block = binaries["probe"].ljust(2048 if large else 1024, b"\0") + bytes(
            range(256)
        ) * (0 if no_stage else 216 if large else 36)
        incoming = deque(
            b"S" + block + b"GX"
            if scenario == "success"
            else b"S" + block
            if scenario == "no_commit"
            else b"S" + block[:200]
            if scenario == "partial"
            else b""
        )
        output = bytearray()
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
        for k, v in regs.items():
            m.reg_write(getattr(x86, "UC_X86_REG_" + k), v)
        state = {"lcr": 3, "ticks": 0, "calls": 0}
        divisors = []

        def pin(em, port, size, data):
            if port == 0x3FD:
                return 0x60 | int(bool(incoming))
            self.assertEqual(port, 0x3F8)
            return incoming.popleft()

        def pout(em, port, size, value, data):
            if port == 0x3FB:
                state["lcr"] = value
            elif port == 0x3F8:
                if state["lcr"] & 128:
                    divisors.append(value)
                else:
                    output.append(value)
            else:
                self.assertEqual((port, value), (0x3F9, 0))

        def tick(em, access, address, size, value, data):
            state["ticks"] += 1
            em.mem_write(0x46C, struct.pack("<I", state["ticks"] // 10))

        def code(em, address, size, data):
            if address == 0x24000:
                state["calls"] += 1

        def write(em, access, address, size, value, data):
            self.assertTrue(
                0x10580 <= address
                and address + size <= 0x105F4
                or 0x20000 <= address
                and address + size <= 0x22400
                or 0x24000 <= address
                and address + size <= (0x24800 if large else 0x24400)
                or large
                and 0x30000 <= address
                and address + size <= 0x3D800,
                hex(address),
            )

        m.hook_add(uc.UC_HOOK_INSN, pin, None, 1, 0, x86.UC_X86_INS_IN)
        m.hook_add(uc.UC_HOOK_INSN, pout, None, 1, 0, x86.UC_X86_INS_OUT)
        m.hook_add(uc.UC_HOOK_MEM_READ, tick, None, 0x46C, 0x46F)
        m.hook_add(uc.UC_HOOK_MEM_WRITE, write)
        m.hook_add(uc.UC_HOOK_CODE, code)
        m.emu_start(0xF49, 0xF0100, count=12000000)
        self.assertEqual(m.reg_read(x86.UC_X86_REG_CS), 0xF000)
        for k, v in regs.items():
            if k != "CS":
                self.assertEqual(
                    m.reg_read(getattr(x86, "UC_X86_REG_" + k)),
                    v + 4 if k == "ESP" else v,
                    k,
                )
        self.assertEqual(divisors, [1, 12])
        self.assertEqual(state["calls"], int(scenario == "success"))
        expected = (
            b"S" + block + b"OK\r\nFNFS"
            if scenario == "success"
            else b"S" + block + b"FS"
            if scenario == "no_commit"
            else b"S" + block[:200] + b"FS"
            if scenario == "partial"
            else b"FS"
        )
        self.assertEqual(output, expected)

    def test_fast_call_and_return(self):
        self.emulate("success")

    def test_uncommitted_upload_never_runs(self):
        self.emulate("no_commit")

    def test_partial_upload_recovers(self):
        self.emulate("partial")

    def test_idle_recovers(self):
        self.emulate("idle")

    def test_large_staged_batch(self):
        self.emulate("success", large=True)

    def test_code_only_session(self):
        self.emulate("success", large=True, no_stage=True)

    def test_code_only_uncommitted_recovers(self):
        self.emulate("no_commit", large=True, no_stage=True)
