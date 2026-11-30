"""Emulate MCA inventory, checking all port writes and setup cleanup."""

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
class PosTests(unittest.TestCase):
    def emulate(
        self, board=0xFF, setup=0x70, uart_ready=True, esdi=False, changed=False
    ):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "pos.bin"
            subprocess.run(
                [
                    "nasm",
                    "-f",
                    "bin",
                    *(["-DESDI_STATUS=1"] if esdi else []),
                    "tools/ps2_basic/pos.asm",
                    "-o",
                    str(binary),
                ],
                check=True,
            )
            payload = binary.read_bytes()
        self.assertEqual(len(payload), 1024)
        machine = uc.Uc(uc.UC_ARCH_X86, uc.UC_MODE_16)
        machine.mem_map(0, 0x100000)
        machine.mem_write(0xF49, payload)
        machine.mem_write(0x105F4, struct.pack("<HH", 0x100, 0xF000))
        values = dict(
            CS=0x60,
            DS=0x60,
            ES=0x60,
            SS=0x60,
            SP=0xFFF4,
            AX=0x1234,
            BX=0x2345,
            CX=0x3456,
            DX=0x4567,
            SI=0x5678,
            DI=0x6789,
            BP=0x789A,
            EFLAGS=0x602,
        )
        for name, value in values.items():
            machine.reg_write(getattr(x86, "UC_X86_REG_" + name), value)
        output, selections, reads = bytearray(), [], []
        current = [setup]
        pos = bytearray.fromhex(
            "ff fc fe ff fe ff ff ff" + " ff" * 48 + " ff dd 14 27 ff ff ff ff"
        )
        if changed:
            pos[2] = 0xFF  # Another enabled adapter must prevent ESDI activation.
        original = bytes(pos)
        writes = []
        samples = []

        def port_in(emulator, port, size, data):
            self.assertEqual(size, 1)
            if port == 0x94:
                return board
            if port == 0x96:
                return setup
            if port == 0x3FD:
                self.assertEqual(current[0], setup if not selections else 0)
                return 0x20 if uart_ready else 0
            if port == 0x3512:
                self.assertTrue(esdi)
                self.assertEqual(current[0], 0)
                self.assertEqual(pos[58:60], bytes([0x15, 0x2F]))
                self.assertEqual(emulator.reg_read(x86.UC_X86_REG_EFLAGS) & 0x200, 0)
                samples.append(0x08)
                return 0x08
            self.assertTrue(0x100 <= port <= 0x107)
            self.assertEqual(emulator.reg_read(x86.UC_X86_REG_EFLAGS) & 0x200, 0)
            self.assertTrue(8 <= current[0] <= 15)
            reads.append((current[0] - 8, port - 0x100))
            return (
                pos[(current[0] - 8) * 8 + port - 0x100]
                if esdi
                else (current[0] - 8) * 8 + port - 0x100
            )

        def port_out(emulator, port, size, value, data):
            self.assertEqual(size, 1)
            if port == 0x3F8:
                output.append(value)
                return
            if port in (0x102, 0x103):
                self.assertTrue(esdi)
                self.assertEqual(current[0], 15)
                self.assertEqual(emulator.reg_read(x86.UC_X86_REG_EFLAGS) & 0x200, 0)
                writes.append((port, value))
                pos[56 + port - 0x100] = value
                return
            self.assertEqual(port, 0x96)
            self.assertEqual(emulator.reg_read(x86.UC_X86_REG_EFLAGS) & 0x200, 0)
            selections.append(value)
            current[0] = value

        machine.hook_add(uc.UC_HOOK_INSN, port_in, None, 1, 0, x86.UC_X86_INS_IN)
        machine.hook_add(uc.UC_HOOK_INSN, port_out, None, 1, 0, x86.UC_X86_INS_OUT)
        machine.hook_add(
            uc.UC_HOOK_CODE,
            lambda em, address, size, data: (
                em.emu_stop() if address == 0xF0100 else None
            ),
        )
        machine.emu_start(0xF49, 0, count=1000000)
        for name, value in values.items():
            expected = 0xF000 if name == "CS" else value + 4 if name == "SP" else value
            self.assertEqual(
                machine.reg_read(getattr(x86, "UC_X86_REG_" + name)), expected
            )
        self.assertEqual(machine.reg_read(x86.UC_X86_REG_IP), 0x100)
        refused = board & 0xA0 != 0xA0 or setup & 0x8F != 0
        active = esdi and not changed and not refused
        self.assertEqual(
            selections,
            []
            if refused
            else [n for slot in range(8, 16) for n in (slot, 0)]
            + ([15, 0, 15, 0] if active else []),
        )
        self.assertEqual(
            writes,
            [(0x103, 0x2F), (0x102, 0x15), (0x102, 0x14), (0x103, 0x27)]
            if active
            else [],
        )
        self.assertEqual(samples, [8] * 16 if active else [])
        self.assertEqual(bytes(pos), original)
        self.assertEqual(
            reads,
            []
            if refused
            else [(slot, reg) for slot in range(8) for reg in range(8)]
            + ([(7, 2), (7, 3)] if active else []),
        )
        expected = b"POS1" + bytes(
            [board, setup if board & 0xA0 == 0xA0 else 0xFF, int(refused)]
        )
        expected += b"\xff" * 64 if refused else original if esdi else bytes(range(64))
        if esdi:
            expected += (
                bytes([8]) * 16 + bytes([0x14, 0x27, 0]) if active else b"\xff" * 19
            )
        self.assertEqual(output, expected if uart_ready else b"")

    def test_inventory(self):
        self.emulate()

    def test_uart_timeout_after_cleanup(self):
        self.emulate(uart_ready=False)

    def test_system_board_setup_refused(self):
        self.emulate(board=0x7F)

    def test_adapter_setup_refused(self):
        self.emulate(setup=0x78)

    def test_channel_reset_refused(self):
        self.emulate(setup=0xF0)

    def test_esdi_status_and_restore(self):
        self.emulate(esdi=True)

    def test_esdi_status_uart_timeout_after_restore(self):
        self.emulate(esdi=True, uart_ready=False)

    def test_esdi_refuses_changed_inventory(self):
        self.emulate(esdi=True, changed=True)
