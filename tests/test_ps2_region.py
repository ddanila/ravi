"""Optional emulation of PC004's bounded conventional-memory diagnostic."""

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
class RegionTests(unittest.TestCase):
    def emulate(self, kib=1, fault=False, uart_ready=True, bad_map=False):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "region.bin"
            source = Path(__file__).parents[1] / "tools/ps2_basic/region.asm"
            subprocess.run(
                [
                    "nasm",
                    "-f",
                    "bin",
                    f"-DEND_SEG={0x2000 + kib * 64}",
                    str(source),
                    "-o",
                    str(binary),
                ],
                check=True,
            )
            payload = binary.read_bytes()
        self.assertEqual(len(payload), 1024)
        machine = uc.Uc(uc.UC_ARCH_X86, uc.UC_MODE_16)
        machine.mem_map(0, 0x100000)
        machine.mem_write(0, bytes(range(256)) * 4096)
        start = 0x600 + 0x949  # Actual PC004 entry placement.
        target, end = 0x20000, 0x20000 + kib * 1024
        stack = 0x600 + 0xFFF4
        machine.mem_write(start, payload)
        machine.mem_write(stack, struct.pack("<HH", 0x100, 0xF000))
        machine.mem_write(0x413, struct.pack("<H", 638 if bad_map else 639))
        machine.mem_write(0x40E, struct.pack("<H", 0x9FC0))
        before = bytes(machine.mem_read(0, 0x100000))
        machine.reg_write(x86.UC_X86_REG_CS, 0x60)
        values = {
            "AX": 0x1234,
            "BX": 0x4321,
            "CX": 0x9876,
            "DX": 0x6789,
            "SI": 0x1111,
            "DI": 0x2222,
            "BP": 0x3333,
            "DS": 0x60,
            "ES": 0x60,
            "SS": 0x60,
            "SP": 0xFFF4,
            "EFLAGS": 0x602,
        }
        for name, value in values.items():
            machine.reg_write(getattr(x86, "UC_X86_REG_" + name), value)
        output = bytearray()
        target_writes = set()
        bad_writes = []
        injected = []

        def memory_read(emulator, access, address, size, value, data):
            # Trigger after backup, at the first pattern-check read of byte 17.
            if fault and address == target + 17 and size == 1 and not injected:
                emulator.mem_write(address, b"\x42")
                injected.append(address)

        def memory_write(emulator, access, address, size, value, data):
            if target <= address and address + size <= end:
                target_writes.update(range(address, address + size))
            elif not (
                start + 512 <= address
                and address + size <= start + 1024
                or stack - 64 <= address
                and address + size <= stack
            ):
                bad_writes.append(address)

        machine.hook_add(uc.UC_HOOK_MEM_READ, memory_read, None, target, end - 1)
        machine.hook_add(uc.UC_HOOK_MEM_WRITE, memory_write)
        machine.hook_add(
            uc.UC_HOOK_INSN,
            lambda *args: 0x20 if uart_ready else 0,
            None,
            1,
            0,
            x86.UC_X86_INS_IN,
        )
        machine.hook_add(
            uc.UC_HOOK_INSN,
            lambda emulator, port, size, value, data: output.append(value),
            None,
            1,
            0,
            x86.UC_X86_INS_OUT,
        )
        machine.hook_add(
            uc.UC_HOOK_CODE,
            lambda emulator, address, size, data: (
                emulator.emu_stop() if address == 0xF0100 else None
            ),
        )
        machine.emu_start(start, 0, count=6000000)
        self.assertEqual(machine.reg_read(x86.UC_X86_REG_CS), 0xF000)
        self.assertEqual(machine.reg_read(x86.UC_X86_REG_IP), 0x100)
        for name, value in values.items():
            self.assertEqual(
                machine.reg_read(getattr(x86, "UC_X86_REG_" + name)),
                value + 4 if name == "SP" else value,
            )
        self.assertEqual(bad_writes, [])
        if bad_map:
            self.assertEqual(target_writes, set())
        elif fault:
            self.assertEqual(target_writes, set(range(target, target + 512)))
            self.assertEqual(injected, [target + 17])
        else:
            self.assertEqual(target_writes, set(range(target, end)))
        after = bytearray(machine.mem_read(0, 0x100000))
        # Only the backup buffer and the used stack frame may differ on return.
        after[start + 512 : start + 1024] = before[start + 512 : start + 1024]
        after[stack - 64 : stack] = before[stack - 64 : stack]
        self.assertEqual(after, before)
        expected = (
            b"REGION REFUSED\r\n"
            if bad_map
            else (b"REGION FAIL\r\n" if fault else b"REGION PASS\r\n")
        )
        self.assertEqual(output, expected if uart_ready else b"")

    def test_full_32k_preserved(self):
        self.emulate(kib=32)

    def test_failure_restores_original_and_stops(self):
        self.emulate(fault=True)

    def test_uart_timeout_returns_with_original_memory(self):
        self.emulate(uart_ready=False)

    def test_changed_memory_map_refuses_writes(self):
        self.emulate(bad_map=True)
