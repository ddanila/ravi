"""Exercise CMOS capture and restoration with synthetic I/O, never live ports."""

import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

try:
    import unicorn as uc
    from unicorn import x86_const as x86
except ModuleNotFoundError:
    uc = None

sys.path.insert(0, str(Path(__file__).parents[1] / "tools/ps2_basic"))
import cmos_backup as backup  # noqa: E402


class CmosTests(unittest.TestCase):
    @unittest.skipUnless(uc and shutil.which("nasm"), "requires unicorn and NASM")
    def run_capture(self, pending=False, tx_timeout=False, locked=False):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "payload.bin"
            subprocess.run(
                ["nasm", "-f", "bin", "tools/ps2_basic/cmos_read.asm", "-o", str(path)],
                check=True,
            )
            payload = path.read_bytes()
        self.assertLessEqual(len(payload), 1024)
        m = uc.Uc(uc.UC_ARCH_X86, uc.UC_MODE_16)
        m.mem_map(0, 0x100000)
        m.mem_write(0xF49, payload)
        m.mem_write(0x105F4, struct.pack("<HH", 0x100, 0xF000))
        identity = bytes(range(16))
        m.mem_write(0xFFFF0, identity)
        regs = dict(
            CS=0x60,
            DS=0x60,
            ES=0x60,
            SS=0x60,
            SP=0xFFF4,
            AX=0x1234,
            BX=0x5678,
            CX=0xABCD,
            DX=0xDCBA,
            SI=0x123,
            DI=0x456,
            BP=0x789,
            EFLAGS=0x602,
        )
        for key, value in regs.items():
            m.reg_write(getattr(x86, "UC_X86_REG_" + key), value)
        state = dict(index=13, needs_read=False)
        contents = bytes(range(64))
        output, returned, reads = bytearray(), [], []

        def pin(em, port, size, data):
            self.assertEqual(size, 1)
            if state["needs_read"]:
                self.assertEqual(port, 0x71)
            if port == 0x61:
                return 0x80 if pending else 0
            if port == 0x92:
                return 8 if locked else 0
            if port == 0x3FD:
                return 0 if tx_timeout else 0x60
            self.assertEqual(port, 0x71)
            state["needs_read"] = False
            reads.append(state["index"] & 63)
            return contents[state["index"] & 63]

        def pout(em, port, size, value, data):
            self.assertEqual(size, 1)
            self.assertFalse(state["needs_read"])
            if port == 0x3F8:
                output.append(value)
                self.assertEqual(state["index"], 13)
                return
            self.assertEqual(port, 0x70)  # data port writes prohibited
            self.assertFalse(em.reg_read(x86.UC_X86_REG_EFLAGS) & 0x200)
            state["index"] = value
            state["needs_read"] = True

        def code(em, address, size, data):
            if address == 0xF0100:
                returned.append(True)
                em.emu_stop()

        m.hook_add(uc.UC_HOOK_INSN, pin, None, 1, 0, x86.UC_X86_INS_IN)
        m.hook_add(uc.UC_HOOK_INSN, pout, None, 1, 0, x86.UC_X86_INS_OUT)
        m.hook_add(uc.UC_HOOK_CODE, code)
        m.emu_start(0xF49, 0, count=1000000)
        self.assertEqual(returned, [True])
        for key, value in regs.items():
            if key != "CS":
                self.assertEqual(
                    m.reg_read(getattr(x86, "UC_X86_REG_" + key)),
                    value + 4 if key == "SP" else value,
                    key,
                )
        self.assertEqual(state, dict(index=13, needs_read=False))
        self.assertEqual(reads, [] if pending else [*range(64), 13])
        if tx_timeout:
            self.assertEqual(output, b"")
        else:
            self.assertEqual(output[:4], b"C641")
            self.assertEqual(output[6], int(pending))
            self.assertEqual(output[5], 8 if locked else 0)
            self.assertEqual(output[8:24], identity)
            self.assertEqual(output[24:], b"\xff" * 64 if pending else contents)

    def test_capture_all_bytes(self):
        self.run_capture()

    def test_pending_parity_refuses_cmos_access(self):
        self.run_capture(pending=True)

    def test_timeout_returns_with_nmi_enabled(self):
        self.run_capture(tx_timeout=True)

    def test_locked_area_flag_recorded(self):
        self.run_capture(locked=True)


class RestoreTests(unittest.TestCase):
    def fixture(self):
        main = bytearray(64)
        main[10:14] = bytes([0x26, 2, 0x70, 0x80])
        main[16:19] = b"\x40\0\0"
        main[50:52] = backup.binascii.crc_hqx(main[16:50], 65535).to_bytes(2, "big")
        ids = struct.pack("<8H", 0xFCFF, *([0xFFFF] * 6), 0xDDFF)
        extended = bytearray((i * 13 + 7) & 255 for i in range(2048))
        for i in range(8):
            extended[35 * i : 35 * i + 2] = ids[2 * i : 2 * i + 2]
        extended[353:355] = backup.binascii.crc_hqx(extended[:353], 65535).to_bytes(
            2, "big"
        )
        return dict(
            zip(
                backup.FILES,
                (
                    bytes(main),
                    bytes(extended),
                    bytes.fromhex("ea5be000f030332f33302f383700f84b"),
                    ids,
                ),
            )
        )

    @unittest.skipUnless(uc and shutil.which("nasm"), "requires unicorn and NASM")
    def run_restore(
        self, kind, start=0, apply=True, fault=None, tx_timeout=False, data=None
    ):
        data = self.fixture() if data is None else data
        backup.qualify(data)
        with tempfile.TemporaryDirectory() as work:
            payload = backup.build_restore(Path(work), data, kind, start, apply)
        self.assertLessEqual(len(payload), 1024)
        m = uc.Uc(uc.UC_ARCH_X86, uc.UC_MODE_16)
        m.mem_map(0, 0x100000)
        m.mem_write(0xF49, payload)
        m.mem_write(0x105F4, struct.pack("<HH", 0x100, 0xF000))
        m.mem_write(
            0xFFFF0, b"\0" * 16 if fault == "identity" else data[backup.FILES[2]]
        )
        regs = dict(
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
        for key, value in regs.items():
            m.reg_write(getattr(x86, "UC_X86_REG_" + key), value)
        state = dict(index=13, extindex=0x321, slot=0, needs_read=False)
        main = bytearray([0x55] * 64)
        main[11] = 2
        extended = bytearray([0x55] * 2048)
        main_before = bytes(main)
        ext_before = bytes(extended)
        output, writes, returned = bytearray(), [], []
        fail_at = 15 if kind else start + 5

        def pin(em, port, size, unused):
            self.assertEqual(size, 1)
            if state["needs_read"]:
                self.assertEqual(port, 0x71)
            if port == 0x61:
                return 0x80 if fault == "parity" else 0
            if port == 0x92:
                return 8 if fault == "locked" else 0
            if port == 0x94:
                return 0xFF
            if port == 0x96:
                return 0x70
            if port in (0x100, 0x101):
                slot = state["slot"] - 8
                self.assertIn(slot, range(8))
                return (
                    0
                    if fault == "slot"
                    else data[backup.FILES[3]][slot * 2 + port - 0x100]
                )
            if port == 0x74:
                return state["extindex"] & 255
            if port == 0x75:
                return state["extindex"] >> 8
            if port == 0x76:
                return extended[state["extindex"]]
            if port == 0x71:
                self.assertTrue(state["needs_read"], "CMOS access requires fresh index")
                state["needs_read"] = False
                return main[state["index"] & 63]
            self.assertEqual(port, 0x3FD)
            return 0 if tx_timeout else 0x60

        def pout(em, port, size, value, unused):
            self.assertEqual(size, 1)
            if state["needs_read"]:
                self.assertEqual(port, 0x71)
            if port == 0x3F8:
                output.append(value)
                return
            self.assertFalse(em.reg_read(x86.UC_X86_REG_EFLAGS) & 0x200)
            if port == 0x96:
                state["slot"] = value
                return
            if port == 0x74:
                state["extindex"] = (state["extindex"] & 0xFF00) | value
                return
            if port == 0x75:
                state["extindex"] = (state["extindex"] & 255) | (value << 8)
                return
            if port == 0x70:
                state["index"] = value
                state["needs_read"] = True
                return
            self.assertIn(port, (0x71, 0x76))
            index = state["index"] & 63 if port == 0x71 else state["extindex"]
            writes.append((port, index, value))
            if port == 0x71:
                self.assertTrue(state["needs_read"], "CMOS write requires fresh index")
                state["needs_read"] = False
                self.assertNotIn(index, (12, 13))
                if fault != "readback" or index != fail_at:
                    main[index] = value
            elif fault != "readback" or index != fail_at:
                extended[index] = value

        def code(em, address, size, unused):
            if address == 0xF0100:
                returned.append(True)
                em.emu_stop()

        m.hook_add(uc.UC_HOOK_INSN, pin, None, 1, 0, x86.UC_X86_INS_IN)
        m.hook_add(uc.UC_HOOK_INSN, pout, None, 1, 0, x86.UC_X86_INS_OUT)
        m.hook_add(uc.UC_HOOK_CODE, code)
        m.emu_start(0xF49, 0, count=1000000)
        self.assertEqual(returned, [True])
        for key, value in regs.items():
            if key != "CS":
                self.assertEqual(
                    m.reg_read(getattr(x86, "UC_X86_REG_" + key)),
                    value + 4 if key == "SP" else value,
                    key,
                )
        status = (
            1
            if fault in ("identity", "parity", "locked", "slot")
            else 2
            if fault == "readback"
            else 0
        )
        self.assertEqual(
            output,
            b""
            if tx_timeout
            else b"CRS1" + bytes([status, kind]) + struct.pack("<H", start),
        )
        self.assertEqual(
            state, dict(index=13, extindex=0x321, slot=0, needs_read=False)
        )
        if not apply or status == 1:
            self.assertEqual(writes, [])
        elif status == 0:
            if kind:
                expected = bytearray(data[backup.FILES[0]])
                expected[12:14] = main_before[12:14]
                self.assertEqual(main, expected)
                self.assertEqual(extended, ext_before)
            else:
                expected = bytearray(ext_before)
                expected[start : start + 512] = data[backup.FILES[1]][
                    start : start + 512
                ]
                self.assertEqual(extended, expected)
                self.assertEqual(main, main_before)
        else:
            if kind:
                self.assertEqual(main[11], 2)  # RTC unfrozen on error
            self.assertLess(len(writes), 64 if kind else 512)

    def test_all_extended_chunks(self):
        for start in (0, 512, 1024, 1536):
            with self.subTest(start=start):
                self.run_restore(0, start)

    def test_main_writable_bytes_and_rtc_cleanup(self):
        self.run_restore(1)

    def test_default_dry_run_does_not_write_cmos(self):
        self.run_restore(0, apply=False)

    def test_guards_refuse_before_writes(self):
        for fault in ("identity", "parity", "locked", "slot"):
            with self.subTest(fault=fault):
                self.run_restore(0, fault=fault)

    def test_readback_failure_cleanup(self):
        for kind in (0, 1):
            with self.subTest(kind=kind):
                self.run_restore(kind, fault="readback")

    def test_uart_timeout_returns(self):
        self.run_restore(1, tx_timeout=True)

    def test_crc_and_hardware_checks(self):
        for name, index in [
            (backup.FILES[0], 20),
            (backup.FILES[1], 50),
            (backup.FILES[2], 4),
            (backup.FILES[3], 0),
        ]:
            data = self.fixture()
            bad = bytearray(data[name])
            bad[index] ^= 1
            data[name] = bytes(bad)
            with self.subTest(name=name), self.assertRaises(ValueError):
                backup.qualify(data)

    def test_current_backup_without_memory_card(self):
        data = backup.load(
            Path(__file__).resolve().parents[1]
            / "reports/pc004-2026-12-03-clock/before/backup"
        )
        self.assertEqual(data[backup.FILES[3]][:2], b"\xff\xff")
        self.assertEqual(data[backup.FILES[0]][11], 7)

    def test_archived_pc004_backup_restore(self):
        data = backup.load(
            Path(__file__).resolve().parents[1]
            / "reports/pc004-2026-12-02-cmos-backup/backup"
        )
        for start in (0, 512, 1024, 1536):
            self.run_restore(0, start, data=data)
        self.run_restore(1, data=data)
