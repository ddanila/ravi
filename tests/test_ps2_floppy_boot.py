"""CPU qualification of the floppy receiver and RAM-only sector staging."""

import collections
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    import unicorn as uc
    from unicorn import x86_const as x86
except ImportError:
    uc = None

ROOT = Path(__file__).parents[1]
SOURCE = ROOT / "tools/ps2_basic"


@unittest.skipUnless(shutil.which("nasm"), "requires NASM")
class InstallerTests(unittest.TestCase):
    def test_reads_retry_only_after_clean_return(self):
        with mock.patch.object(sys, "path", [str(SOURCE), *sys.path]):
            spec = importlib.util.spec_from_file_location(
                "installer", SOURCE / "install_floppy_boot.py"
            )
            installer = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(installer)
        original = bytearray(512)
        original[11:13] = b"\0\2"
        original[19:21] = b"\x40\x0b"
        original[24:28] = b"\x12\0\2\0"
        original[510:] = b"\x55\xaa"
        real_run = subprocess.run
        for framing_error in (False, True):
            with tempfile.TemporaryDirectory() as work:
                path = Path(work)
                expected = path / "expected.bin"
                expected.write_bytes(original)
                out = path / "output"
                calls = []

                def run(command, **kwargs):
                    if command[0] == "nasm":
                        return real_run(command, **kwargs)
                    calls.append(command)
                    if framing_error:
                        raise subprocess.CalledProcessError(1, command)
                    directory = Path(command[command.index("--output") + 1])
                    directory.mkdir()
                    (directory / "sector-candidate.bin").write_bytes(original)
                    (directory / "result.json").write_text(
                        json.dumps(
                            {
                                "sector_read_success": len(calls) == 3,
                                "position": {"restore_failed": 0},
                            }
                        )
                    )

                argv = [
                    "installer",
                    "--port",
                    "unused",
                    "--expected-boot",
                    str(expected),
                    "--output",
                    str(out),
                    "--write-boot-sector",
                ]
                with (
                    mock.patch.object(sys, "argv", argv),
                    mock.patch.object(installer.subprocess, "run", run),
                    mock.patch.object(
                        installer.os,
                        "open",
                        side_effect=RuntimeError("stop before serial"),
                    ),
                    mock.patch("builtins.print"),
                    self.assertRaises((RuntimeError, subprocess.CalledProcessError)),
                ):
                    installer.main()
                report = json.loads((out / "result.json").read_text())
                self.assertFalse(report["write_requested"])
                self.assertEqual(len(calls), 1 if framing_error else 3)
                if not framing_error:
                    self.assertEqual(report["before_successful_attempt"], 3)
                    self.assertEqual((out / "original-boot.bin").read_bytes(), original)


@unittest.skipUnless(uc and shutil.which("nasm"), "requires Unicorn and NASM")
class BootTests(unittest.TestCase):
    def build(self, directory, source, *defines):
        binary = Path(directory) / (source + ".bin")
        subprocess.run(
            ["nasm", "-f", "bin", *defines, str(SOURCE / source), "-o", str(binary)],
            check=True,
        )
        return binary.read_bytes()

    def test_boot_two_uploads_return_and_bpb(self):
        with tempfile.TemporaryDirectory() as work:
            original = Path(work) / "original.bin"
            original.write_bytes(bytes(range(256)) * 2)
            boot = self.build(work, "floppy_boot.asm", f'-DORIGINAL_BOOT="{original}"')
            probe = self.build(work, "probe.asm").ljust(1024, b"\0")
        self.assertEqual(len(boot), 512)
        self.assertEqual(boot[11:62], original_data := (bytes(range(256)) * 2)[11:62])
        self.assertEqual(len(original_data), 51)
        self.assertEqual(boot[8:11], b"\x20\x33\x79")
        self.assertEqual(boot[510:], b"\x55\xaa")
        for cs, ip in ((0, 0x7C00), (0x7C0, 0)):
            machine = uc.Uc(uc.UC_ARCH_X86, uc.UC_MODE_16)
            machine.mem_map(0, 0x100000)
            machine.mem_write(0x7C00, boot)
            machine.reg_write(x86.UC_X86_REG_CS, cs)
            machine.reg_write(x86.UC_X86_REG_IP, ip)
            incoming = collections.deque((probe + b"G") * 2)
            output = bytearray()
            video = bytearray()
            writes = []
            initialized = False
            entered = []

            def read_port(emulator, port, size, data):
                if port == 0x3FD:
                    return 0x20 | bool(incoming)
                self.assertEqual(port, 0x3F8)
                return incoming.popleft()

            def write_port(emulator, port, size, value, data):
                nonlocal initialized
                if port == 0x3FC:
                    initialized = True
                elif port == 0x3F8 and initialized:
                    output.append(value)

            def interrupt(emulator, number, data):
                self.assertEqual(number, 0x10)
                video.append(emulator.reg_read(x86.UC_X86_REG_AL))

            def step(emulator, address, size, data):
                if address == 0xF49:
                    entered.append(
                        tuple(
                            emulator.reg_read(reg)
                            for reg in (
                                x86.UC_X86_REG_CS,
                                x86.UC_X86_REG_DS,
                                x86.UC_X86_REG_ES,
                                x86.UC_X86_REG_SS,
                                x86.UC_X86_REG_SP,
                            )
                        )
                    )
                # Stop only once the second probe actually returned to resident code.
                if len(output) == 2056 and 0x600 <= address < 0x800:
                    emulator.emu_stop()

            machine.hook_add(uc.UC_HOOK_INSN, read_port, None, 1, 0, x86.UC_X86_INS_IN)
            machine.hook_add(
                uc.UC_HOOK_INSN, write_port, None, 1, 0, x86.UC_X86_INS_OUT
            )
            machine.hook_add(uc.UC_HOOK_INTR, interrupt)
            machine.hook_add(uc.UC_HOOK_CODE, step)
            machine.hook_add(
                uc.UC_HOOK_MEM_WRITE,
                lambda m, a, address, size, v, d: writes.append((address, size)),
            )
            machine.emu_start(0x7C00, 0, count=1000000)
            self.assertEqual(bytes(output), (probe + b"OK\r\n") * 2)
            self.assertIn(b"RAVI COM1 9600 ready", bytes(video))
            self.assertEqual(entered, [(0x60, 0x60, 0x60, 0x60, 0xFFF4)] * 2)
            for address, size in writes:
                self.assertTrue(
                    0x600 <= address
                    and address + size <= 0x800
                    or 0xF49 <= address
                    and address + size <= 0x1349
                    or 0x10500 <= address
                    and address + size <= 0x105F8
                )

    def test_stage_echo_and_preservation(self):
        image = bytes(range(256)) * 2
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "boot.bin"
            path.write_bytes(image)
            payload = self.build(work, "stage_boot.asm", f'-DBOOT_IMAGE="{path}"')
        machine = uc.Uc(uc.UC_ARCH_X86, uc.UC_MODE_16)
        machine.mem_map(0, 0x100000)
        machine.mem_write(0xF49, payload)
        machine.mem_write(0x105F4, b"\0\1\0\x30")
        registers = {
            "CS": 0x60,
            "DS": 0x60,
            "ES": 0x60,
            "SS": 0x60,
            "SP": 0xFFF4,
            "EAX": 0x12345678,
            "EBX": 0x98765432,
            "ECX": 0xDEADBEEF,
            "EDX": 0xABCD1234,
            "ESI": 12345,
            "EDI": 98765,
            "EBP": 45678,
            "EFLAGS": 0x602,
        }
        for name, value in registers.items():
            machine.reg_write(getattr(x86, "UC_X86_REG_" + name), value)
        output = bytearray()
        writes = []
        machine.hook_add(
            uc.UC_HOOK_INSN, lambda *args: 0x20, None, 1, 0, x86.UC_X86_INS_IN
        )
        machine.hook_add(
            uc.UC_HOOK_INSN,
            lambda m, p, s, v, d: output.append(v),
            None,
            1,
            0,
            x86.UC_X86_INS_OUT,
        )
        machine.hook_add(
            uc.UC_HOOK_MEM_WRITE,
            lambda m, a, address, size, v, d: writes.append((address, size)),
        )
        machine.hook_add(
            uc.UC_HOOK_CODE,
            lambda m, address, s, d: m.emu_stop() if address == 0x30100 else None,
        )
        machine.emu_start(0xF49, 0, count=100000)
        self.assertEqual(output, image)
        self.assertEqual(bytes(machine.mem_read(0x20000, 512)), image)
        for name, value in registers.items():
            if name != "CS":
                self.assertEqual(
                    machine.reg_read(getattr(x86, "UC_X86_REG_" + name)),
                    value + 4 if name == "SP" else value,
                )
        for address, size in writes:
            self.assertTrue(
                0x10580 <= address
                and address + size <= 0x105F4
                or 0x20000 <= address
                and address + size <= 0x20200
            )

    def test_writer_rejects_other_targets(self):
        with tempfile.TemporaryDirectory() as work:
            for define in (
                "-DHEAD=1",
                "-DCYLINDER=1",
                "-DSECTOR=2",
                "-DSECTORS=2",
                "-DPOSITION=0",
            ):
                command = [
                    "nasm",
                    "-f",
                    "bin",
                    "-DWRITE_BOOT=1",
                    "-DREAD_DATA=1",
                    "-DPOSITION=1",
                    "-DSECTOR=1",
                    define,
                    str(SOURCE / "floppy_id.asm"),
                    "-o",
                    str(Path(work) / "bad.bin"),
                ]
                result = subprocess.run(command, capture_output=True)
                self.assertNotEqual(result.returncode, 0)
