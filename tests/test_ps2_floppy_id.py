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
class FloppyIdTests(unittest.TestCase):
    def emulate(
        self,
        uart_ready=True,
        failure=None,
        read=False,
        head=0,
        extra=False,
        audit=False,
    ):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "ram.bin"
            source = Path(__file__).parents[1] / "tools/ps2_basic/floppy_id.asm"
            subprocess.run(
                [
                    "nasm",
                    "-f",
                    "bin",
                    "-DPOLLS=30",
                    "-DSPIN=20",
                    f"-DREAD_DATA={int(read)}",
                    f"-DHEAD={head}",
                    f"-DAUDIT={int(audit)}",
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
        sector = bytes(range(256)) * 2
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
                return 0xF0 if data_fifo else 0xD0 if fifo else 0x80
            if port == 0x3F5:
                if data_fifo:
                    return data_fifo.pop(0)
                self.assertTrue(fifo)
                value = fifo.pop(0)
                if not fifo:
                    settling = 5
                return value
            self.assertIn(port, (0x3F0, 0x3F1, 0x3F2))
            return (0x46 | head * 8) if port == 0x3F0 else 0

        def port_write(emulator, port, size, value, data):
            nonlocal reset, stalled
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
                    command.clear()
                return
            self.assertEqual(port, 0x3F5)
            command.append(value)
            length = {3: 3, 4: 2, 0x4A: 2, 0x46: 9, 8: 1}.get(command[0])
            self.assertIsNotNone(length, "Unexpected controller opcode")
            if len(command) == length:
                commands.append(command[:])
                if command[0] in (0x4A, 0x46):
                    if failure == "timeout":
                        stalled = True
                    else:
                        fifo.extend(media_result)
                        if command[0] == 0x46:
                            data_fifo.extend(sector + (b"X" if extra else b""))
                elif command[0] == 4:
                    fifo.extend([0x10 | head * 4])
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
                or start <= address < start + 1024
                or read
                and 0x20000 <= address
                and address + size <= 0x20200
            )
        expected_stage = 1 if failure == "busy" else 2 if failure or extra else 0
        if uart_ready:
            self.assertEqual(len(output), 536 if read else 30 if audit else 22)
            self.assertEqual(output[:5], b"FDR1\x00" if read else b"FDI1\x00")
            self.assertEqual(output[5], expected_stage)
            if not failure and not extra:
                self.assertEqual(output[8], 7)
                self.assertEqual(list(output[9:16]), media_result)
                if read:
                    self.assertEqual(output[22:24], b"\0\2")
                    self.assertEqual(output[24:], sector)
        else:
            self.assertEqual(output, b"")
        if failure == "busy":
            self.assertEqual(controls, [])
            self.assertEqual(commands, [])
        else:
            self.assertEqual(controls[0], 28)
            self.assertEqual(controls[-1], 12)
            expected_commands = [[3, 0xDF, 0xFE if audit else 0x11 if read else 0x10]]
            if audit:
                expected_commands.append([4, head * 4])
            expected_commands.append(
                [0x46, head * 4, 0, head, 5, 2, 5, 0x1B, 0xFF]
                if read
                else [0x4A, head * 4]
            )
            self.assertEqual(commands[: len(expected_commands)], expected_commands)
            if audit and uart_ready:
                self.assertEqual(output[22], 0x10 | head * 4)
                self.assertEqual(output[24], 0x46 | head * 8)
                if not failure:
                    self.assertEqual(output[25:27], bytes([0x46 | head * 8]) * 2)
            self.assertEqual(reset, failure == "timeout" or extra)

    def test_id_and_return(self):
        self.emulate()

    def test_timeout_resets_stops_motor_and_returns(self):
        self.emulate(failure="timeout")

    def test_busy_refused_without_changes(self):
        self.emulate(failure="busy")

    def test_uart_timeout_returns_with_motor_off(self):
        self.emulate(uart_ready=False)

    def test_head_one_id(self):
        self.emulate(head=1)

    def test_read_sector(self):
        self.emulate(read=True, head=1)

    def test_read_timeout(self):
        self.emulate(read=True, failure="timeout")

    def test_read_refusal(self):
        self.emulate(read=True, failure="busy")

    def test_read_uart_timeout(self):
        self.emulate(read=True, uart_ready=False)

    def test_extra_data_aborts_before_buffer_overflow(self):
        self.emulate(read=True, extra=True)

    def test_audit_head_zero(self):
        self.emulate(audit=True)

    def test_audit_head_one(self):
        self.emulate(audit=True, head=1)

    def test_audit_timeout_returns(self):
        self.emulate(audit=True, failure="timeout")
