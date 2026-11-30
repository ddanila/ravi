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
class FloppyFormatTests(unittest.TestCase):
    def emulate(self, uart_ready=True, failure=None, head=0, extra=False):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "ram.bin"
            source = Path(__file__).parents[1] / "tools/ps2_basic/floppy_format.asm"
            subprocess.run(
                [
                    "nasm",
                    "-f",
                    "bin",
                    "-DPOLLS=30",
                    "-DSPIN=20",
                    "-DREAD_DATA=1",
                    f"-DHEAD={head}",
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
        # Deliberately nonzero entry offset and DS/ES distinct from CS.
        start = 0x31800
        machine.mem_write(start, payload)
        machine.mem_write(0x9000, b"\x00\x01\x00\x20")
        machine.reg_write(x86.UC_X86_REG_CS, 0x3000)
        values = {
            "EAX": 0xABCD1234,
            "EBX": 0xABCD4321,
            "ECX": 0xABCD9876,
            "EDX": 0xABCD6789,
            "ESI": 0xABCD1111,
            "EDI": 0xABCD2222,
            "EBP": 0xABCD3333,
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
        commands = []
        fifo = []
        command = []
        controls = []
        reset = False
        stalled = False
        media_result = [head * 4, 0, 0, 0, head, 5, 2]
        ids = bytes(v for r in range(1, 19) for v in (0, head, r, 2))
        received_ids = []
        formatting = False
        data_fifo = []
        settling = 0

        def port_read(emulator, port, size, data):
            nonlocal settling
            self.assertEqual(size, 1)
            if port == 0x3FD:
                return 0x20 if uart_ready else 0
            if port == 0x3F4:
                if failure == "busy":
                    return 0x10
                if stalled:
                    return 0x10
                if settling:
                    settling -= 1
                    return 0x10
                return 0xB0 if formatting else 0xD0 if fifo else 0x80
            if port == 0x3F5:
                if data_fifo:
                    return data_fifo.pop(0)
                self.assertTrue(fifo)
                value = fifo.pop(0)
                if not fifo:
                    settling = 5
                return value
            self.assertIn(port, (0x3F0, 0x3F1, 0x3F2))
            return (
                (0x56 if failure == "not_track_zero" else 0x46) if port == 0x3F0 else 0
            )

        def port_write(emulator, port, size, value, data):
            nonlocal reset, stalled, formatting
            self.assertEqual(size, 1)
            if port == 0x3F8:
                output.append(value)
                return
            if port == 0x3F7:
                self.assertEqual(value, 0)
                return
            if port == 0x3F2:
                self.assertIn(value, (8, 12, 28))
                controls.append(value)
                if value == 8:
                    reset = True
                    stalled = False
                    fifo.clear()
                    data_fifo.clear()
                    formatting = False
                    command.clear()
                return
            self.assertEqual(port, 0x3F5)
            if formatting:
                received_ids.append(value)
                if len(received_ids) == 72 and not extra:
                    formatting = False
                    fifo.extend(media_result)
                return
            command.append(value)
            length = {3: 3, 0x4D: 6, 8: 1}.get(command[0])
            self.assertIsNotNone(length, "Unexpected controller opcode")
            if len(command) == length:
                commands.append(command[:])
                if command[0] == 0x4D:
                    if failure == "timeout":
                        stalled = True
                    elif failure == "protected":
                        fifo.extend([0x40 | head * 4, 2, 0, 0, head, 0, 2])
                    else:
                        formatting = True
                elif command[0] == 8:
                    fifo.extend([0xC0, 0])
                command.clear()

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
            self.assertTrue(
                0x8F80 <= address
                and address + size <= 0x9000
                or start + payload.index(b"FDF1") <= address
                and address + size <= start + payload.index(b"FDF1") + 24
            )
        packet_offset = payload.index(b"FDF1")
        self.assertEqual(
            bytes(machine.mem_read(start, packet_offset)), payload[:packet_offset]
        )
        expected_stage = (
            1
            if failure == "busy"
            else 4
            if failure == "not_track_zero"
            else 2
            if failure == "timeout" or extra
            else 0
        )
        if uart_ready:
            self.assertEqual(len(output), 24)
            self.assertEqual(output[:5], b"FDF1\x00")
            self.assertEqual(output[5], expected_stage)
            if not failure and not extra:
                self.assertEqual(output[8], 7)
                self.assertEqual(list(output[9:16]), media_result)
                self.assertEqual(output[22:24], b"H\0")
        else:
            self.assertEqual(output, b"")
        if failure == "not_track_zero":
            self.assertEqual(controls, [28, 12])
            self.assertEqual(commands, [])
        elif failure == "busy":
            self.assertEqual(controls, [])
            self.assertEqual(commands, [])
        else:
            self.assertEqual(controls[0], 28)
            self.assertEqual(controls[-1], 12)
            self.assertEqual(
                commands[:2], [[3, 0xDF, 0x11], [0x4D, head * 4, 2, 18, 0x6C, 0xF6]]
            )
            self.assertEqual(bytes(received_ids), b"" if failure else ids)
            self.assertEqual(reset, failure == "timeout" or extra)

    def test_format_head_zero(self):
        self.emulate()

    def test_format_head_one(self):
        self.emulate(head=1)

    def test_timeout_resets_motor_off(self):
        self.emulate(failure="timeout")

    def test_write_protected(self):
        self.emulate(failure="protected")

    def test_busy_refuses(self):
        self.emulate(failure="busy")

    def test_uart_timeout_returns(self):
        self.emulate(uart_ready=False)

    def test_extra_request_aborts_before_more_ids(self):
        self.emulate(extra=True)

    def test_not_track_zero_refuses_before_format(self):
        self.emulate(failure="not_track_zero")
