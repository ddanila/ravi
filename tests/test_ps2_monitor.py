"""Execute the assembled monitor against real P2 packets, without hardware."""

import shutil
import struct
import tempfile
import unittest

from ravi.backends.ps2.protocol import Op, Status, decode, frame
from ravi.integrity import crc16_ccitt

try:
    import unicorn as uc
    from unicorn import x86_const as x86
except ImportError:
    uc = None


@unittest.skipUnless(uc and shutil.which("nasm"), "requires Unicorn and NASM")
class MonitorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ravi.backends.ps2.build import build

        with tempfile.TemporaryDirectory() as directory:
            cls.bootstrap, cls.image = build(directory)

    def run_monitor(self, requests, memory=None, *, bootstrap=False, fault=None):
        machine = uc.Uc(uc.UC_ARCH_X86, uc.UC_MODE_16)
        machine.mem_map(0, 0x200000)
        machine.mem_write(0x90000, self.image)
        machine.mem_write(0x10500, struct.pack("<HH", 0x100, 0xF000))
        if memory:
            for address, data in memory.items():
                machine.mem_write(address, data)
        if bootstrap:
            machine.mem_write(0xA00, self.bootstrap)
            machine.mem_write(0x413, struct.pack("<H", 639))
            machine.mem_write(0x40E, struct.pack("<H", 0x9FC0))
        machine.reg_write(x86.UC_X86_REG_CS, 0x60 if bootstrap else 0x9000)
        machine.reg_write(x86.UC_X86_REG_IDTR, (0, 0, 0xFFFF, 0))
        for name, value in {
            "SS": 0x60,
            "SP": 0xFF00,
            "DS": 0x60,
            "ES": 0x60,
            "EFLAGS": 0x602,
        }.items():
            machine.reg_write(getattr(x86, "UC_X86_REG_" + name), value)
        incoming = bytearray((self.image if bootstrap else b"") + b"".join(requests))
        output = bytearray()

        def read(emulator, port, size, data):
            if port == 0x3FD:
                return 0x20 | bool(incoming)
            if port == 0x3F8:
                return incoming.pop(0) if incoming else 0
            return {
                0xE0: 0xC2,
                0xE1: 0xC2,
                0x92: 2,
                0x94: 0xA0,
                0x100: 0xFF,
                0x101: 0xFE,
                0x103: 0xF0,
            }.get(port, 0)

        def interrupt(emulator, number, data):
            if number == 0x15:
                emulator.reg_write(x86.UC_X86_REG_AX, 1024)
                emulator.reg_write(
                    x86.UC_X86_REG_EFLAGS, emulator.reg_read(x86.UC_X86_REG_EFLAGS) & ~1
                )
            else:
                raise AssertionError(f"Unexpected interrupt {number}")

        machine.hook_add(uc.UC_HOOK_INTR, interrupt)
        machine.hook_add(uc.UC_HOOK_INSN, read, None, 1, 0, x86.UC_X86_INS_IN)
        machine.hook_add(
            uc.UC_HOOK_INSN,
            lambda e, p, s, v, d: output.append(v) if p == 0x3F8 else None,
            None,
            1,
            0,
            x86.UC_X86_INS_OUT,
        )
        machine.hook_add(
            uc.UC_HOOK_CODE, lambda e, a, s, d: e.emu_stop() if a == 0xF0100 else None
        )
        state = {"writes": 0, "injected": False}

        def memory_fault(emulator, access, address, size, value, data):
            if access == uc.UC_MEM_WRITE:
                state["writes"] += size
            elif not state["injected"] and state["writes"] >= (
                3328 if fault == "restore" else 256
            ):
                emulator.mem_write(0x20000, b"\xfe")
                state["injected"] = True

        if fault:
            machine.hook_add(
                uc.UC_HOOK_MEM_READ | uc.UC_HOOK_MEM_WRITE,
                memory_fault,
                begin=0x20000,
                end=0x200FF,
            )
        machine.emu_start(0xA00 if bootstrap else 0x90000, 0, count=2000000)
        self.assertEqual(
            machine.reg_read(x86.UC_X86_REG_CS),
            0xF000,
            (hex(machine.reg_read(x86.UC_X86_REG_IP)), output.hex(), incoming.hex()),
        )
        self.assertEqual(machine.reg_read(x86.UC_X86_REG_DS), 0x60)
        self.assertEqual(machine.reg_read(x86.UC_X86_REG_SS), 0x60)
        self.assertEqual(machine.reg_read(x86.UC_X86_REG_SP), 0xFF04)
        self.assertEqual(machine.reg_read(x86.UC_X86_REG_EFLAGS), 0x602)
        if bootstrap:
            prefix = b"LDR1" + self.image + b"RDY1"
            self.assertEqual(bytes(output[: len(prefix)]), prefix)
            del output[: len(prefix)]
        replies = []
        while output:
            length = struct.unpack_from("<H", output, 6)[0] + 10
            replies.append(decode(bytes(output[:length])))
            del output[:length]
        return machine, replies

    def test_identify_exit(self):
        _, replies = self.run_monitor([frame(Op.IDENTIFY, 1), frame(Op.EXIT, 2)])
        self.assertTrue(replies[0][2].startswith(b"P2"))
        self.assertEqual(replies[-1], (Status.OK, 2, b""))

    def test_write_read_protection(self):
        m, r = self.run_monitor(
            [
                frame(Op.WRITE, 1, struct.pack("<I", 0x20000) + b"abc"),
                frame(Op.READ, 2, struct.pack("<IH", 0x20000, 3)),
                frame(Op.WRITE, 3, struct.pack("<I", 0x90000) + b"bad"),
                frame(Op.EXIT, 4),
            ]
        )
        self.assertEqual(r[1][2], b"abc")
        self.assertEqual(r[2][0], Status.RANGE)
        self.assertEqual(bytes(m.mem_read(0x90000, 3)), self.image[:3])

    def test_bad_crc_and_duplicate_not_executed(self):
        bad = bytearray(frame(Op.WRITE, 1, struct.pack("<I", 0x20000) + b"x"))
        bad[-1] ^= 1
        m, r = self.run_monitor(
            [
                bytes(bad),
                frame(Op.WRITE, 2, struct.pack("<I", 0x20000) + b"a"),
                frame(Op.WRITE, 2, struct.pack("<I", 0x20000) + b"b"),
                frame(Op.EXIT, 3),
            ]
        )
        self.assertEqual(bytes(m.mem_read(0x20000, 1)), b"a")
        self.assertEqual(len(r), 2)

    def test_preserving_patterns(self):
        original = bytes(range(256))
        m, r = self.run_monitor(
            [frame(Op.TEST, 1, struct.pack("<I", 0x20000)), frame(Op.EXIT, 2)],
            {0x20000: original},
        )
        self.assertEqual(r[0][0], Status.OK)
        self.assertEqual(bytes(m.mem_read(0x20000, 256)), original)

    def test_call_output_and_exit(self):
        payload = bytes.fromhex("b04b9a03000090cb")
        _, r = self.run_monitor(
            [
                frame(Op.WRITE, 1, struct.pack("<I", 0x70000) + payload),
                frame(
                    Op.SEAL, 2, struct.pack("<HH", len(payload), crc16_ccitt(payload))
                ),
                frame(Op.CALL, 3),
                frame(Op.EXIT, 4),
            ]
        )
        self.assertEqual(r[2], (Status.OUTPUT, 3, b"K"))
        self.assertEqual(r[3], (Status.OK, 3, b""))

    def test_call_without_seal(self):
        _, r = self.run_monitor([frame(Op.CALL, 1), frame(Op.EXIT, 2)])
        self.assertEqual(r[0][0], Status.UNSEALED)

    def test_extended_read_write_restore(self):
        original = bytes(range(256))
        m, r = self.run_monitor(
            [
                frame(Op.EXTENDED_INFO, 1),
                frame(Op.READ, 2, struct.pack("<IH", 0x190000, 256)),
                frame(Op.TEST, 3, struct.pack("<I", 0x190000)),
                frame(Op.READ, 4, struct.pack("<IH", 0x190000, 256)),
                frame(Op.EXIT, 5),
            ],
            {0x190000: original},
        )
        self.assertEqual(struct.unpack_from("<I", r[0][2])[0], 0x200000)
        self.assertEqual(r[1][2], original)
        self.assertEqual(r[2][0], Status.OK)
        self.assertEqual(r[3][2], original)
        self.assertEqual(bytes(m.mem_read(0x190000, 256)), original)

    def test_bootstrap_full_transfer_and_return(self):
        _, replies = self.run_monitor(
            [frame(Op.IDENTIFY, 1), frame(Op.EXIT, 2)], bootstrap=True
        )
        self.assertEqual(len(replies), 2)

    def test_pattern_fault_restores_original(self):
        original = bytes(range(256))
        m, replies = self.run_monitor(
            [frame(Op.TEST, 1, struct.pack("<I", 0x20000)), frame(Op.EXIT, 2)],
            {0x20000: original},
            fault="pattern",
        )
        self.assertEqual(replies[0][0], Status.FAILED)
        self.assertEqual(bytes(m.mem_read(0x20000, 256)), original)

    def test_restore_failure_requires_explicit_recovery(self):
        original = bytes(range(256))
        m, replies = self.run_monitor(
            [
                frame(Op.TEST, 1, struct.pack("<I", 0x20000)),
                frame(Op.EXIT, 2),
                frame(Op.RECOVER, 3, b"\x02"),
                frame(Op.EXIT, 4),
            ],
            {0x20000: original},
            fault="restore",
        )
        self.assertEqual(
            [r[0] for r in replies],
            [Status.RESTORE_FAILED, Status.RESTORE_FAILED, Status.OK, Status.OK],
        )
        self.assertEqual(bytes(m.mem_read(0x20000, 256)), original)

    def test_unknown_high_range_and_wrap_rejected(self):
        _, replies = self.run_monitor(
            [
                frame(Op.WRITE, 1, struct.pack("<I", 0xFFFFFFFF) + b"ab"),
                frame(Op.READ, 2, struct.pack("<IH", 0x100000, 1)),
                frame(Op.EXIT, 3),
            ]
        )
        self.assertEqual(
            [r[0] for r in replies], [Status.RANGE, Status.RANGE, Status.OK]
        )

    def test_output_flushes_full_frames_and_final_remainder(self):
        payload = bytes.fromhex("b90102b04b9a03000090e2f9cb")
        _, replies = self.run_monitor(
            [
                frame(Op.WRITE, 1, struct.pack("<I", 0x70000) + payload),
                frame(
                    Op.SEAL, 2, struct.pack("<HH", len(payload), crc16_ccitt(payload))
                ),
                frame(Op.CALL, 3),
                frame(Op.EXIT, 4),
            ]
        )
        output = [data for status, request, data in replies if status == Status.OUTPUT]
        self.assertEqual([len(data) for data in output], [256, 256, 1])
        self.assertEqual(b"".join(output), b"K" * 513)
