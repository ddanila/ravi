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
        position=False,
        cylinder=0,
        seek_failure=None,
        sectors=1,
        sector_start=5,
        head_load=16,
        write=False,
        dma=False,
        format_track=False,
        write_track=False,
        seek_spin=None,
        batch=0,
    ):
        write = write or write_track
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
                    *(
                        [f"-DSEEK_SPIN={seek_spin}", "-DSEEK_RETRIES=240"]
                        if seek_spin
                        else []
                    ),
                    f"-DREAD_DATA={int(read)}",
                    f"-DWRITE_BOOT={int(write and not write_track)}",
                    f"-DWRITE_TRACK={int(write_track)}",
                    f"-DBATCH_TRACKS={batch}",
                    f"-DDMA_TRANSFER={int(dma)}",
                    f"-DFORMAT_TRACK={int(format_track)}",
                    f"-DSECTORS={sectors}",
                    f"-DSECTOR={sector_start}",
                    f"-DHEAD_LOAD={head_load}",
                    f"-DHEAD={head}",
                    f"-DAUDIT={int(audit)}",
                    f"-DPOSITION={int(position)}",
                    f"-DCYLINDER={cylinder}",
                    str(source),
                    "-o",
                    str(binary),
                ],
                check=True,
            )
            payload = binary.read_bytes()
        self.assertEqual(len(payload), 2048 if batch else 1024)
        machine = uc.Uc(uc.UC_ARCH_X86, uc.UC_MODE_16)
        machine.mem_map(0, 0x100000)
        # Deliberately nonzero entry offset and DS/ES distinct from CS.
        start = 0x24800 if batch else 0x31800
        machine.mem_write(start, payload)
        machine.mem_write(0x9000, b"\x00\x01\x00\x20")
        machine.reg_write(x86.UC_X86_REG_CS, 0x2400 if batch else 0x3000)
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
        sector = b"".join(
            bytes((i + n) & 255 for i in range(512)) for n in range(sectors)
        )
        if format_track:
            sector = bytes(v for r in range(1, 19) for v in (cylinder, head, r, 2))
        batch_data = b"".join(
            bytes((v + t * 31) & 255 for v in sector) for t in range(batch)
        )
        media = {}
        if batch:
            machine.mem_write(0x30000, batch_data)
        elif write:
            machine.mem_write(0x20000, sector)
        data_fifo = []
        settling = 0
        pending_seek = []
        recal_count = 0
        dma_original = bytes.fromhex("34 12 05 67 45 0c")
        dma_regs = bytearray(dma_original)
        dma_function = 0
        dma_pointer = 0
        dma_masked = False
        dma_flip = 0

        def port_read(emulator, port, size, data):
            nonlocal settling, dma_pointer
            self.assertEqual(size, 1)
            if dma and port == 0x1A:
                base = {0x32: 0, 0x52: 3, 0x72: 5}[dma_function]
                value = dma_regs[base + dma_pointer]
                dma_pointer += 1
                return value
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
                return (
                    (0xB0 if write else 0xF0) if data_fifo else 0xD0 if fifo else 0x80
                )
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
            nonlocal \
                reset, \
                stalled, \
                recal_count, \
                dma_function, \
                dma_pointer, \
                dma_masked, \
                dma_flip
            self.assertEqual(size, 1)
            if dma and port in (0x18, 0x1A, 0x0C, 0x0B, 0x04, 0x81, 0x05, 0x0A):
                if port == 0x18:
                    dma_function, dma_pointer = value, 0
                    if value == 0x92:
                        self.assertFalse(data_fifo)
                        dma_masked = True
                elif port == 0x1A:
                    self.assertTrue(dma_masked)
                    base = {0x22: 0, 0x42: 3, 0x72: 5}[dma_function]
                    dma_regs[base + dma_pointer] = value
                    dma_pointer += 1
                elif port == 0x0C:
                    dma_flip = 0
                elif port == 0x0B:
                    if batch:
                        self.assertIn(value, (0x46, 0x4A))
                    else:
                        self.assertEqual(value, 0x4A if write or format_track else 0x46)
                    dma_regs[5] = 0x04 if value == 0x4A else 0x0C
                elif port in (0x04, 0x05):
                    dma_regs[(0 if port == 4 else 3) + dma_flip] = value
                    dma_flip ^= 1
                elif port == 0x81:
                    dma_regs[2] = value
                else:
                    self.assertEqual(value, 2)
                    dma_masked = False
                return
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
            if write and data_fifo:
                self.assertEqual(value, data_fifo.pop(0))
                return
            command.append(value)
            length = {
                3: 3,
                4: 2,
                0x4A: 2,
                0x46: 9,
                0x45: 9,
                0x4D: 6,
                8: 1,
                7: 2,
                15: 3,
            }.get(command[0])
            self.assertIsNotNone(length, "Unexpected controller opcode")
            if len(command) == length:
                commands.append(command[:])
                if command[0] in (0x4A, 0x46, 0x45, 0x4D):
                    if failure == "timeout":
                        stalled = True
                    else:
                        fifo.extend(media_result)
                        if command[0] in (0x46, 0x45, 0x4D):
                            if dma:
                                self.assertFalse(dma_masked)
                                track = (
                                    (command[2] - cylinder) * 2 + command[3]
                                    if batch
                                    else 0
                                )
                                address = (
                                    0x30000 + track * 9216
                                    if batch and command[0] == 0x45
                                    else 0x20000
                                )
                                self.assertEqual(
                                    int.from_bytes(dma_regs[:3], "little"), address
                                )
                                self.assertEqual(
                                    int.from_bytes(dma_regs[3:5], "little"),
                                    len(sector) - 1,
                                )
                                if batch:
                                    if command[0] == 0x45:
                                        actual = bytes(
                                            emulator.mem_read(address, len(sector))
                                        )
                                        self.assertEqual(
                                            actual,
                                            batch_data[
                                                track * 9216 : (track + 1) * 9216
                                            ],
                                        )
                                        media[track] = actual
                                    else:
                                        actual = media[track]
                                        if failure == "verify" or (
                                            failure == "verify_after_2" and track == 2
                                        ):
                                            actual = (
                                                bytes([actual[0] ^ 255]) + actual[1:]
                                            )
                                        emulator.mem_write(address, actual)
                                elif write or format_track:
                                    self.assertEqual(
                                        bytes(emulator.mem_read(address, len(sector))),
                                        sector,
                                    )
                                else:
                                    emulator.mem_write(address, sector)
                                dma_regs[:3] = (address + len(sector)).to_bytes(
                                    3, "little"
                                )
                                dma_regs[3:5] = b"\xff\xff"
                            else:
                                data_fifo.extend(sector + (b"X" if extra else b""))
                elif command[0] == 4:
                    fifo.extend([0x10 | head * 4])
                elif command[0] in (7, 15):
                    if command[0] == 7:
                        recal_count += 1
                    target = 0 if command[0] == 7 else command[2]
                    st0 = 0x20
                    if seek_failure == "restore" and recal_count >= 3:
                        st0 = 0x70
                    if seek_failure == "77steps" and recal_count == 1:
                        st0 = 0x70
                    if command[0] == 15 and seek_failure == "wrong_pcn":
                        target = 9
                    if command[0] == 15 and seek_failure == "error":
                        st0 = 0x70
                    pending_seek[:] = (
                        [0x80]
                        if command[0] == 15 and seek_failure == "timeout"
                        else [st0, target]
                    )
                elif command[0] == 8:
                    fifo.extend(pending_seek or [0x80])
                    pending_seek.clear()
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
        machine.emu_start(start, 0, count=3000000)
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
                or start <= address < start + len(payload)
                or batch
                and 0x30000 <= address
                and address + size <= 0x30000 + len(batch_data)
                or read
                and 0x20000 <= address
                and address + size <= 0x20000 + 512 * sectors
            )
        expected_stage = (
            3
            if seek_failure in ("wrong_pcn", "error", "timeout")
            else 1
            if failure == "busy"
            else 2
            if failure or extra
            else 0
        )
        if uart_ready:
            if batch:
                self.assertEqual(
                    output[46:48],
                    bytes(
                        [
                            2
                            if failure == "verify_after_2"
                            else 0
                            if failure
                            else batch,
                            batch,
                        ]
                    ),
                )
                del output[46:48]
            self.assertEqual(
                len(output),
                (
                    24 + (len(batch_data) if batch else len(sector))
                    if read
                    else 30
                    if audit
                    else 22
                )
                + (7 if position else 0)
                + (15 if dma else 0),
            )
            if position:
                offset = 24 if read else 30 if audit else 22
                if failure != "busy":
                    self.assertEqual(
                        output[offset + 4 : offset + 7],
                        b"\x70\0\1" if seek_failure == "restore" else b"\x20\0\0",
                    )
                del output[offset : offset + 7]
            if dma:
                if failure != "busy" and not seek_failure:
                    self.assertEqual(output[24:30], dma_original)
                    self.assertEqual(output[30:36], dma_original)
                    self.assertEqual(output[38], 1)
                del output[24:39]
            self.assertEqual(
                output[:5],
                b"FDB1\x00"
                if batch
                else b"FDF2\x00"
                if format_track
                else b"FDW2\x00"
                if write_track
                else b"FDW1\x00"
                if write
                else b"FDR1\x00"
                if read
                else b"FDI1\x00",
            )
            self.assertEqual(output[5], expected_stage)
            if (
                not failure
                and not extra
                and seek_failure not in ("wrong_pcn", "error", "timeout")
            ):
                self.assertEqual(output[8], 7)
                self.assertEqual(list(output[9:16]), media_result)
                if read:
                    self.assertEqual(
                        int.from_bytes(output[22:24], "little"), len(sector)
                    )
                    self.assertEqual(output[24:], batch_data if batch else sector)
        else:
            self.assertEqual(output, b"")
        if failure == "busy":
            self.assertEqual(controls, [])
            self.assertEqual(commands, [])
        else:
            self.assertEqual(controls[0], 28)
            self.assertEqual(controls[-1], 12)
            expected_commands = [
                [
                    3,
                    0x8F if position else 0xDF,
                    0xFE if audit else head_load | int(read and not dma),
                ]
            ]
            if position:
                expected_commands.extend(
                    [[7, 0], [8], [7, 0], [8], [15, 0, cylinder], [8]]
                )
            if audit:
                expected_commands.append([4, head * 4])
            expected_commands.append(
                [0x4D, head * 4, 2, 18, 0x6C, 0xF6]
                if format_track
                else [
                    0x45 if write else 0x46,
                    head * 4,
                    cylinder,
                    head,
                    sector_start,
                    2,
                    18 if dma else sector_start + sectors - 1,
                    0x1B,
                    0xFF,
                ]
                if read
                else [0x4A, head * 4]
            )
            if seek_failure in ("wrong_pcn", "error", "timeout"):
                self.assertFalse(any(c[0] in (0x46, 0x45, 0x4A) for c in commands))
            else:
                self.assertEqual(commands[: len(expected_commands)], expected_commands)
            if audit and uart_ready:
                self.assertEqual(output[22], 0x10 | head * 4)
                self.assertEqual(output[24], 0x46 | head * 8)
                if not failure:
                    self.assertEqual(output[25:27], bytes([0x46 | head * 8]) * 2)
            self.assertEqual(
                reset,
                failure in ("timeout", "verify", "verify_after_2")
                or extra
                or seek_failure in ("wrong_pcn", "error", "timeout"),
            )
        if dma:
            self.assertEqual(dma_regs, dma_original)
            self.assertEqual(dma_masked, failure != "busy" and not seek_failure)

    def test_dma_sector_and_register_restoration(self):
        self.emulate(dma=True, read=True, position=True, sector_start=1)

    def test_dma_timeout_resets_before_restoring_registers(self):
        self.emulate(dma=True, read=True, position=True, failure="timeout")

    def test_dma_busy_refusal_does_not_touch_dma(self):
        self.emulate(dma=True, read=True, position=True, failure="busy")

    def test_dma_seek_failure_does_not_touch_dma(self):
        self.emulate(dma=True, read=True, position=True, seek_failure="error")

    def test_dma_full_track(self):
        self.emulate(dma=True, read=True, position=True, sectors=18, sector_start=1)

    def test_dma_boot_write(self):
        self.emulate(dma=True, read=True, write=True, position=True, sector_start=1)

    def test_dma_boot_write_timeout(self):
        self.emulate(
            dma=True,
            read=True,
            write=True,
            position=True,
            sector_start=1,
            failure="timeout",
        )

    def test_dma_format_head_zero(self):
        self.emulate(dma=True, read=True, format_track=True, position=True)

    def test_dma_format_head_one(self):
        self.emulate(dma=True, read=True, format_track=True, position=True, head=1)

    def test_dma_format_timeout_returns(self):
        self.emulate(
            dma=True, read=True, format_track=True, position=True, failure="timeout"
        )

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

    def test_position_outer_cylinder(self):
        self.emulate(position=True, cylinder=79)

    def test_position_sector_head_one(self):
        self.emulate(position=True, cylinder=40, read=True, head=1)

    def test_position_read_timeout_restores(self):
        self.emulate(position=True, cylinder=79, failure="timeout")

    def test_position_wrong_pcn_aborts(self):
        self.emulate(position=True, cylinder=40, seek_failure="wrong_pcn")

    def test_position_seek_error_aborts(self):
        self.emulate(position=True, cylinder=40, seek_failure="error")

    def test_position_seek_timeout_aborts(self):
        self.emulate(position=True, cylinder=40, seek_failure="timeout")

    def test_position_second_recalibration_covers_77_steps(self):
        self.emulate(position=True, cylinder=79, seek_failure="77steps")

    def test_position_busy_refusal(self):
        self.emulate(position=True, failure="busy")

    def test_position_audit(self):
        self.emulate(position=True, cylinder=40, audit=True)

    def test_position_restore_failure_is_reported(self):
        self.emulate(position=True, cylinder=79, seek_failure="restore")

    def test_full_track_preserves_state_and_bounds(self):
        self.emulate(
            read=True, position=True, cylinder=79, head=1, sectors=18, sector_start=1
        )

    def test_full_track_overflow_resets_and_returns(self):
        self.emulate(read=True, position=True, sectors=18, sector_start=1, extra=True)

    def test_long_head_load_read(self):
        self.emulate(read=True, position=True, head_load=254)

    def test_boot_write_only_one_sector(self):
        self.emulate(read=True, write=True, position=True, sector_start=1)

    def test_boot_write_timeout_resets_and_returns(self):
        self.emulate(
            read=True, write=True, position=True, sector_start=1, failure="timeout"
        )

    def test_boot_write_extra_request_aborts(self):
        self.emulate(read=True, write=True, position=True, sector_start=1, extra=True)

    def test_boot_write_seek_error_prevents_write(self):
        self.emulate(
            read=True, write=True, position=True, sector_start=1, seek_failure="error"
        )

    def test_full_track_dma_write(self):
        self.emulate(
            read=True,
            position=True,
            cylinder=79,
            head=1,
            sectors=18,
            sector_start=1,
            dma=True,
            write_track=True,
        )

    def test_full_track_write_timeout(self):
        self.emulate(
            read=True,
            position=True,
            cylinder=79,
            head=1,
            sectors=18,
            sector_start=1,
            dma=True,
            write_track=True,
            failure="timeout",
        )

    def test_format_last_cylinder(self):
        self.emulate(
            read=True, position=True, cylinder=79, head=1, dma=True, format_track=True
        )

    def test_short_seek_polling(self):
        self.emulate(
            read=True,
            position=True,
            cylinder=79,
            head=1,
            sectors=18,
            sector_start=1,
            dma=True,
            write_track=True,
            seek_spin=1,
        )

    def test_six_track_batch(self):
        self.emulate(
            read=True,
            position=True,
            cylinder=77,
            sectors=18,
            sector_start=1,
            dma=True,
            write_track=True,
            batch=6,
        )

    def test_batch_readback_mismatch_recovers(self):
        self.emulate(
            read=True,
            position=True,
            cylinder=77,
            sectors=18,
            sector_start=1,
            dma=True,
            write_track=True,
            batch=6,
            failure="verify",
        )

    def test_batch_controller_timeout_recovers(self):
        self.emulate(
            read=True,
            position=True,
            cylinder=77,
            sectors=18,
            sector_start=1,
            dma=True,
            write_track=True,
            batch=6,
            failure="timeout",
        )

    def test_batch_stops_after_partial_verification(self):
        self.emulate(
            read=True,
            position=True,
            cylinder=77,
            sectors=18,
            sector_start=1,
            dma=True,
            write_track=True,
            batch=6,
            failure="verify_after_2",
        )
