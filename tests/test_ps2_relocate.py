"""Optional CPU qualification of the PC004 low-memory relocation diagnostic."""

import re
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


def assemble(dry):
    with tempfile.TemporaryDirectory() as directory:
        binary = Path(directory) / "relocate.bin"
        listing = Path(directory) / "relocate.lst"
        source = Path(__file__).parents[1] / "tools/ps2_basic/relocate.asm"
        subprocess.run(
            [
                "nasm",
                "-f",
                "bin",
                f"-DDRY={int(dry)}",
                "-l",
                str(listing),
                str(source),
                "-o",
                str(binary),
            ],
            check=True,
        )
        symbols, pending = {}, []
        for line in listing.read_text().splitlines():
            address = re.match(r"\s*\d+\s+([0-9A-F]{8})\s", line)
            label = re.search(r"\b([a-z_][a-z_0-9]*):", line)
            if label:
                pending.append(label.group(1))
            if address:
                for name in pending:
                    symbols[name] = int(address.group(1), 16)
                pending.clear()
        return binary.read_bytes(), symbols


@unittest.skipUnless(uc and shutil.which("nasm"), "requires unicorn and NASM")
class RelocationTests(unittest.TestCase):
    def emulate(self, dry=False, fault=None, uart_ready=True):
        payload, symbols = assemble(dry)
        self.assertEqual(len(payload), 1024)
        machine = uc.Uc(uc.UC_ARCH_X86, uc.UC_MODE_16)
        machine.mem_map(0, 0x100000)
        machine.mem_write(0, bytes(range(256)) * 4096)
        start, stack = 0xF49, 0x105F4
        machine.mem_write(start, payload)
        machine.mem_write(stack, struct.pack("<HH", 0x100, 0xF000))
        machine.mem_write(0x413, struct.pack("<H", 639))
        machine.mem_write(0x40E, struct.pack("<H", 0x9FC0))
        original = bytes(machine.mem_read(0, 0x100000))
        machine.reg_write(x86.UC_X86_REG_CS, 0x60)
        idt_limit = 0x100 if fault == "idt_limit" else 0xFFFF
        machine.reg_write(x86.UC_X86_REG_IDTR, (0, 0, idt_limit, 0))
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
        output, io_writes, violations = bytearray(), [], []
        patterned = set()
        state = {
            "phase": "entry",
            "injected": False,
            "recovery": False,
            "command_sent": False,
            "returned": False,
            "dma_reads": 0,
        }
        upper = {0x60000 + value: name for name, value in symbols.items()}

        def instruction(emulator, address, size, data):
            if address == 0xF0100:
                state["returned"] = True
                emulator.emu_stop()
                return
            name = upper.get(address)
            if name == "next_block":
                state["phase"] = "test"
            elif name == "restore":
                state["phase"] = "restore"
            elif name == "compare" and state["phase"] == "restore":
                state["phase"] = "restore_verify"
            elif name == "recovery_wait":
                state["recovery"] = True
            if state["injected"]:
                return
            if fault == "backup_copy" and name == "compare":
                emulator.mem_write(0x20523, b"\x42")
                state["injected"] = True
            elif fault == "backup_disagreement" and name == "verify_backups":
                emulator.mem_write(0x40523, b"\x42")
                state["injected"] = True
            elif fault == "nmi" and name == "pattern_check":
                # Inject the architectural real-mode interrupt frame, then
                # execute the handler selected by the actual relocated IDTR.
                _, base, limit, _ = emulator.reg_read(x86.UC_X86_REG_IDTR)
                self.assertEqual((base, limit), (0x60400, 0x3FF))
                ip, cs = struct.unpack("<HH", emulator.mem_read(base + 8, 4))
                sp = emulator.reg_read(x86.UC_X86_REG_SP) - 6
                flags = emulator.reg_read(x86.UC_X86_REG_EFLAGS)
                old_cs = emulator.reg_read(x86.UC_X86_REG_CS)
                old_ip = emulator.reg_read(x86.UC_X86_REG_IP)
                emulator.mem_write(
                    0x60000 + sp, struct.pack("<HHH", old_ip, old_cs, flags)
                )
                emulator.reg_write(x86.UC_X86_REG_SP, sp)
                emulator.reg_write(x86.UC_X86_REG_EFLAGS, flags & ~0x300)
                emulator.reg_write(x86.UC_X86_REG_CS, cs)
                emulator.reg_write(x86.UC_X86_REG_IP, ip)
                state["injected"] = True

        def memory_read(emulator, access, address, size, value, data):
            if state["injected"]:
                return
            if (
                fault == "pattern"
                and state["phase"] == "test"
                and size == 1
                or fault == "restore"
                and state["phase"] == "restore_verify"
            ):
                emulator.mem_write(address, b"\x42")
                state["injected"] = True

        def memory_write(emulator, access, address, size, value, data):
            allowed = (
                start <= address
                and address + size <= start + 1024
                or stack - 64 <= address
                and address + size <= stack
                or 0x20000 <= address
                and address + size <= 0x62000
            )
            if 0x500 <= address and address + size <= 0x20000:
                if state["phase"] in ("test", "restore"):
                    allowed = True
                    if state["phase"] == "test":
                        patterned.update(range(address, address + size))
                    if (
                        emulator.reg_read(x86.UC_X86_REG_CS) != 0x6000
                        or emulator.reg_read(x86.UC_X86_REG_SS) != 0x6000
                        or emulator.reg_read(x86.UC_X86_REG_EFLAGS) & 0x200
                    ):
                        violations.append(("unsafe execution state", address))
            if not allowed:
                violations.append(("out-of-bounds write", address))

        def port_read(emulator, port, size, data):
            if port == 0x3FD:
                return (32 if uart_ready else 0) | int(
                    state["recovery"] and not state["command_sent"]
                )
            if port == 0x3F8:
                state["command_sent"] = True
                return ord("R")
            if port == 0x08:
                state["dma_reads"] += 1
                if fault == "dma" and state["dma_reads"] == 2:
                    state["injected"] = True
                    return 0x40
            return 0

        machine.hook_add(uc.UC_HOOK_CODE, instruction)
        machine.hook_add(uc.UC_HOOK_MEM_WRITE, memory_write)
        # Restrict the read hook to the injected cell; broad RETF read hooks
        # cause incorrect instruction-pointer behavior in Unicorn 2.1.4.
        machine.hook_add(uc.UC_HOOK_MEM_READ, memory_read, None, 0x522, 0x523)
        machine.hook_add(uc.UC_HOOK_INSN, port_read, None, 1, 0, x86.UC_X86_INS_IN)

        def port_write(emulator, port, size, value, data):
            io_writes.append(port)
            if port == 0x3F8:
                output.append(value)

        machine.hook_add(uc.UC_HOOK_INSN, port_write, None, 1, 0, x86.UC_X86_INS_OUT)
        machine.emu_start(start, 0, count=30000000)
        self.assertTrue(state["returned"], (state, output))
        self.assertEqual(violations, [])
        self.assertTrue(all(port == 0x3F8 for port in io_writes))
        self.assertEqual(machine.reg_read(x86.UC_X86_REG_IDTR)[1:3], (0, idt_limit))
        for name, value in values.items():
            self.assertEqual(
                machine.reg_read(getattr(x86, "UC_X86_REG_" + name)),
                value + 4 if name == "SP" else value,
                name,
            )
        after = bytearray(machine.mem_read(0, 0x100000))
        # Entry's saved frame and payload metadata plus reserved upper workspace.
        for a, b in ((start, start + 1024), (stack - 64, stack), (0x20000, 0x62000)):
            after[a:b] = original[a:b]
        self.assertEqual(after, original)
        if not dry and fault is None:
            self.assertEqual(patterned, set(range(0x500, 0x20000)))
        if dry or fault in ("backup_copy", "dma", "idt_limit"):
            self.assertEqual(patterned, set())
        if fault and fault != "idt_limit":
            self.assertTrue(state["injected"])
        expected = {
            "pattern": b"LOW TEST FAIL RESTORED\r\n",
            "backup_copy": b"LOW COPY FAIL\r\n",
            "backup_disagreement": b"LOW BACKUP FAIL: R/S\r\nLOW TEST FAIL RESTORED\r\n",
            "restore": b"LOW RESTORE FAIL: R/S\r\nLOW TEST FAIL RESTORED\r\n",
            "dma": b"LOW REFUSED\r\n",
            "idt_limit": b"LOW REFUSED\r\n",
            "nmi": b"LOW NMI RESTORED\r\n",
        }.get(fault, b"LOW DRY PASS\r\n" if dry else b"LOW TEST PASS\r\n")
        self.assertEqual(output, expected if uart_ready else b"")

    def test_dry_round_trip(self):
        self.emulate(dry=True)

    def test_all_low_patterns_and_restoration(self):
        self.emulate()

    def test_pattern_failure_restores(self):
        self.emulate(fault="pattern")

    def test_bad_copy_refuses_patterns(self):
        self.emulate(fault="backup_copy")

    def test_backup_disagreement_waits_for_recovery(self):
        self.emulate(dry=True, fault="backup_disagreement")

    def test_restoration_failure_waits_for_recovery(self):
        self.emulate(dry=True, fault="restore")

    def test_new_dma_activity_refuses_patterns(self):
        self.emulate(fault="dma")

    def test_nmi_restores_and_returns(self):
        self.emulate(fault="nmi")

    def test_uart_timeout_returns(self):
        self.emulate(dry=True, uart_ready=False)

    def test_short_interrupt_table_refuses(self):
        self.emulate(dry=True, fault="idt_limit")
