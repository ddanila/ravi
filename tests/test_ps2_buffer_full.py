"""Full-buffer scratch isolation, snapshot restoration, and serial framing."""

import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "tools/ps2_basic"))
import run_esdi_buffer_test as runner  # noqa: E402
from run_regions import receive  # noqa: E402

try:
    import unicorn as uc
    from unicorn import x86_const as x86
except ImportError:
    uc = None


@unittest.skipUnless(uc and shutil.which("nasm"), "requires unicorn and NASM")
class FullScratchTests(unittest.TestCase):
    def execute(
        self, source, defines, expected, target=0x20000, copy_source=None, corrupt=False
    ):
        with tempfile.TemporaryDirectory() as d:
            binary = Path(d) / "payload.bin"
            subprocess.run(
                [
                    "nasm",
                    "-f",
                    "bin",
                    *[f"-D{k}={v}" for k, v in defines.items()],
                    str(ROOT / "tools/ps2_basic" / source),
                    "-o",
                    str(binary),
                ],
                check=True,
            )
            payload = binary.read_bytes()
        self.assertEqual(len(payload), 1024)
        m = uc.Uc(uc.UC_ARCH_X86, uc.UC_MODE_16)
        m.mem_map(0, 0x100000)
        m.mem_write(0x31800, payload)
        m.mem_write(0x9000, struct.pack("<HH", 0x100, 0xF000))
        m.mem_write(0x1FFFF, b"\xcc" * (0x8002))
        if copy_source is not None:
            m.mem_write(copy_source, expected)
        regs = dict(
            CS=0x3000,
            DS=0x4000,
            ES=0x5000,
            SS=0,
            SP=0x9000,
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
        output = bytearray()

        def pin(em, port, size, data):
            self.assertEqual((port, size), (0x3FD, 1))
            return 0x20

        def pout(em, port, size, value, data):
            self.assertEqual((port, size), (0x3F8, 1))
            output.append(value)

        def write(em, access, address, size, value, data):
            self.assertTrue(
                0x8F80 <= address
                and address + size <= 0x9000
                or target <= address
                and address + size <= target + 16384
                or 0x31800 <= address
                and address + size <= 0x31C00
            )
            if corrupt and address == target + 16382:
                em.mem_write(target, b"\x99")

        m.hook_add(uc.UC_HOOK_INSN, pin, None, 1, 0, x86.UC_X86_INS_IN)
        m.hook_add(uc.UC_HOOK_INSN, pout, None, 1, 0, x86.UC_X86_INS_OUT)
        m.hook_add(uc.UC_HOOK_MEM_WRITE, write)
        m.hook_add(
            uc.UC_HOOK_CODE, lambda em, a, s, d: em.emu_stop() if a == 0xF0100 else None
        )
        m.emu_start(0x31800, 0, count=500000)
        if not corrupt:
            self.assertEqual(bytes(m.mem_read(target, 16384)), expected)
        self.assertEqual(bytes(m.mem_read(0x1FFFF, 1)), b"\xcc")
        self.assertEqual(bytes(m.mem_read(0x28000, 1)), b"\xcc")
        other = 0x24000 if target == 0x20000 else 0x20000
        self.assertEqual(
            bytes(m.mem_read(other, 16384)),
            expected if copy_source == other else b"\xcc" * 16384,
        )
        for k, v in regs.items():
            self.assertEqual(
                m.reg_read(getattr(x86, "UC_X86_REG_" + k)),
                0xF000 if k == "CS" else v + 4 if k == "SP" else v,
                k,
            )
        return bytes(output)

    def test_all_full_patterns_preserve_backup(self):
        for name, mode, value in runner.PATTERNS:
            with self.subTest(pattern=name):
                self.assertEqual(
                    self.execute(
                        "buffer_prepare.asm",
                        dict(BUFFER_BLOCKS=32, PATTERN_MODE=mode, PATTERN=value),
                        runner.pattern_bytes(mode, value),
                    ),
                    b"PREP\r\n",
                )

    def test_snapshot_save_and_restore(self):
        data = runner.pattern_bytes(2, 0)
        for saving in (0, 1):
            with self.subTest(save=saving):
                self.assertEqual(
                    self.execute(
                        "buffer_copy.asm",
                        dict(SAVE=saving),
                        data,
                        target=0x24000 if saving else 0x20000,
                        copy_source=0x20000 if saving else 0x24000,
                    ),
                    b"BCP1" + bytes([saving, 0]),
                )

    def test_snapshot_corruption_reported(self):
        self.assertEqual(
            self.execute(
                "buffer_copy.asm",
                dict(SAVE=1),
                runner.pattern_bytes(2, 0),
                target=0x24000,
                copy_source=0x20000,
                corrupt=True,
            ),
            b"BCP1\1\1",
        )


class ReceiveTests(unittest.TestCase):
    def test_explicit_large_binary_frame_including_newlines(self):
        data = bytes(range(256)) * 64 + b"Z" * 202
        iterator = iter(data)
        with (
            patch("run_regions.select.select", return_value=([123], [], [])),
            patch(
                "run_regions.os.read",
                side_effect=lambda fd, size: bytes([next(iterator)]),
            ),
        ):
            self.assertEqual(receive(123, length=len(data)), data)

    def test_unsized_reply_still_has_bound(self):
        with (
            patch("run_regions.select.select", return_value=([123], [], [])),
            patch("run_regions.os.read", return_value=b"x"),
        ):
            with self.assertRaisesRegex(ValueError, "Unexpected diagnostic"):
                receive(123)


class RecoveryTests(unittest.TestCase):
    def test_comparison_failure_restores_original(self):
        self.exercise(False)

    def test_uncertain_serial_state_does_not_send_blind_restore(self):
        self.exercise(True)

    def exercise(self, serial_failure):
        import json
        from contextlib import redirect_stdout
        from io import StringIO

        reports = ROOT / "reports"
        snapshot = (
            reports / "pc004-2026-11-30-esdi-buffer-original/map.bin"
        ).read_bytes()
        info = (
            reports / "pc004-2026-11-30-esdi-buffer-extent-info/info.bin"
        ).read_bytes()
        header = (
            reports / "pc004-2026-11-30-esdi-buffer-original/info.bin"
        ).read_bytes()[:202]
        reset = (
            reports / "pc004-2026-11-30-esdi-buffer-cleanup-reset/info.bin"
        ).read_bytes()
        original = bytes(range(256)) * 64
        responses = []

        def add(data):
            responses.extend([data, b"OK\r\n"])

        for data in (
            snapshot,
            info,
            b"PREP\r\n",
            header + original,
            b"BCP1\1\0",
            b"PREP\r\n",
        ):
            add(data)
        if serial_failure:
            responses.append(TimeoutError("injected incomplete frame"))
        else:
            for data in (
                header,
                b"PREP\r\n",
                header + b"X" + b"\0" * 16383,
                reset,
                b"BCP1\0\0",
                header,
                b"PREP\r\n",
                header + original,
                snapshot,
            ):
                add(data)
        with tempfile.TemporaryDirectory() as d:
            port = Path(d) / "port"
            port.touch()
            output = Path(d) / "out"
            with (
                patch.object(
                    sys, "argv", ["test", "--port", str(port), "--output", str(output)]
                ),
                patch.object(runner.send, "configure"),
                patch.object(runner.send, "transfer") as transfer,
                patch.object(runner, "receive", side_effect=responses) as recv,
                redirect_stdout(StringIO()),
            ):
                with self.assertRaises(SystemExit):
                    runner.main()
            result = json.loads((output / "result.json").read_text())
            self.assertFalse(result["success"])
            self.assertEqual(result["original_restored"], not serial_failure)
            self.assertEqual(recv.call_count, len(responses))
            self.assertEqual(transfer.call_count, len(responses))
            if serial_failure:
                self.assertIn("no blind", result["restore_error"])
            else:
                self.assertEqual((output / "restored.bin").read_bytes(), original)
                self.assertEqual(result["patterns"][0]["mismatches"], 1)
