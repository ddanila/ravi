"""Optional CPU-level qualification: run with NASM and the unicorn package."""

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


@unittest.skipUnless(uc and shutil.which("nasm"), "requires unicorn and NASM")
class FloppyStatusTests(unittest.TestCase):
    def emulate(self, uart_ready=True):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "ram.bin"
            source = Path(__file__).parents[1] / "tools/ps2_basic/floppy_status.asm"
            subprocess.run(
                ["nasm", "-f", "bin", str(source), "-o", str(binary)], check=True
            )
            payload = binary.read_bytes()
        self.assertEqual(len(payload), 1024)
        machine = uc.Uc(uc.UC_ARCH_X86, uc.UC_MODE_16)
        machine.mem_map(0, 0x100000)
        # Deliberately nonzero entry offset and DS/ES distinct from CS.
        start = 0x31800
        machine.mem_write(start, payload)
        machine.mem_write(0x9000, b"\x00\x01\x00\x20")
        machine.reg_write(x86.UC_X86_REG_CS, 0x3000)
        values = {
            "AX": 0x1234,
            "BX": 0x4321,
            "CX": 0x9876,
            "DX": 0x6789,
            "SI": 0x1111,
            "DI": 0x2222,
            "BP": 0x3333,
            "DS": 0x4000,
            "ES": 0x5000,
            "SS": 0,
            "SP": 0x9000,
            "EFLAGS": 0x602,  # Also check restoration of the direction flag.
        }
        for name, value in values.items():
            machine.reg_write(getattr(x86, "UC_X86_REG_" + name), value)
        output = bytearray()
        writes = []
        ports = {0x3F0: 0x53, 0x3F1: 0x20, 0x3F2: 0x0C, 0x3F4: 0x80, 0x3F7: 0x80}

        def port_read(emulator, port, size, data):
            self.assertEqual(size, 1)
            if port == 0x3FD:
                return 0x20 if uart_ready else 0
            self.assertIn(port, ports)
            return ports[port]

        def port_write(emulator, port, size, value, data):
            self.assertEqual((port, size), (0x3F8, 1))
            output.append(value)

        machine.hook_add(
            uc.UC_HOOK_MEM_WRITE,
            lambda emulator, access, address, size, value, data: writes.append(
                (address, size)
            ),
        )
        machine.hook_add(
            uc.UC_HOOK_INSN,
            port_read,
            None,
            1,
            0,
            x86.UC_X86_INS_IN,
        )
        machine.hook_add(
            uc.UC_HOOK_INSN,
            port_write,
            None,
            1,
            0,
            x86.UC_X86_INS_OUT,
        )
        # Explicit stop also handles a far return below the starting address.
        machine.hook_add(
            uc.UC_HOOK_CODE,
            lambda emulator, address, size, data: (
                emulator.emu_stop() if address == 0x20100 else None
            ),
        )
        machine.emu_start(start, 0, count=1000000)
        self.assertEqual(machine.reg_read(x86.UC_X86_REG_CS), 0x2000)
        self.assertEqual(machine.reg_read(x86.UC_X86_REG_IP), 0x100)
        for name, value in values.items():
            expected = value + 4 if name == "SP" else value
            self.assertEqual(
                machine.reg_read(getattr(x86, "UC_X86_REG_" + name)), expected
            )
        for address, size in writes:
            self.assertTrue(0x8FC0 <= address and address + size <= 0x9000)
        self.assertEqual(bytes(machine.mem_read(start, 1024)), payload)
        expected = b"FDS1" + bytes(ports.values()) * 16
        self.assertEqual(output, expected if uart_ready else b"")

    def test_read_only_and_return(self):
        self.emulate()

    def test_uart_timeout_returns(self):
        self.emulate(uart_ready=False)
