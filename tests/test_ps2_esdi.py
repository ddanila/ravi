"""Qualify ESDI information-only commands and cleanup against simulated I/O."""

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
class EsdiTests(unittest.TestCase):
    def emulate(
        self,
        query=False,
        fault=None,
        info_cmd=9,
        reset=False,
        hard_reset=False,
        wait=False,
        verify=False,
        read_probe=0,
        adapter=False,
        nondata_cmd=3,
        buffer_dma=0,
        blocks=1,
        buffer_output=True,
        experiment=None,
    ):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "code.bin"
            subprocess.run(
                [
                    "nasm",
                    "-f",
                    "bin",
                    f"-DQUERY={int(query)}",
                    f"-DBUFFER_DMA={buffer_dma}",
                    f"-DBUFFER_BLOCKS={blocks}",
                    f"-DBUFFER_OUTPUT={int(buffer_output)}",
                    f"-DREAD_VERIFY={int(verify)}",
                    f"-DNONDATA_CMD={nondata_cmd}",
                    f"-DREAD_PROBE={read_probe}",
                    f"-DINFO_CMD={info_cmd}",
                    f"-DADAPTER_ONLY={int(adapter)}",
                    f"-DSOFT_RESET={int(reset)}",
                    f"-DHARD_RESET={int(hard_reset)}",
                    f"-DWAIT_PENDING={int(wait)}",
                    "-DPOLL_LIMIT=200",
                    *[f"-D{k}={v}" for k, v in (experiment or {}).items()],
                    "tools/ps2_basic/esdi_info.asm",
                    "-o",
                    str(path),
                ],
                check=True,
            )
            payload = path.read_bytes()
        self.assertEqual(len(payload), 1024)
        m = uc.Uc(uc.UC_ARCH_X86, uc.UC_MODE_16)
        m.mem_map(0, 0x100000)
        m.mem_write(0xF49, payload)
        rom_fixture = bytes(range(256)) * 32
        m.mem_write(0xDC000, rom_fixture)
        m.mem_write(0x105F4, struct.pack("<HH", 0x100, 0xF000))
        regs = dict(
            CS=0x60,
            DS=0x60,
            ES=0x60,
            SS=0x60,
            ESP=0xFFF4,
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
        pos = bytearray.fromhex(
            "ff fc fe ff fe ff ff ff" + " ff" * 48 + " ff dd 14 27 ff ff ff ff"
        )
        if fault == "inventory":
            pos[2] = 0xFF
        original = bytes(pos)
        current = [0]
        pending = [True]
        isr = [0xEA]
        words = [0x01E0]
        if fault == "bad_count":
            words[0] = 0x20E0
        output = bytearray()
        port_writes, cmds, acks = [], [], []
        command = []
        accepting = [False]
        resets = []
        aborts = []
        interrupted = [False]
        dma_function = [0]
        dma_index = [0]
        dma_regs = {
            0x35: bytearray(b"\x50\x34\x12"),
            0x55: bytearray(b"\x34\x12"),
            0x75: bytearray(b"\x40"),
        }
        dma_original = {k: bytes(v) for k, v in dma_regs.items()}
        dma_masked = [True]
        dma_transfers = []
        sector = b"".join(struct.pack("<H", i) for i in range(blocks * 256))
        m.mem_write(0x20000, sector if buffer_dma == 2 else b"X" * (blocks * 512))

        def pin(em, port, size, data):
            if port == 0xA1:
                self.assertTrue((experiment or {}).get("ENABLE_IRQ"))
                return 0xBF if fault == "irq_unmasked" else 0xFF
            if port == 0x1A:
                self.assertTrue(buffer_dma)
                value = dma_regs[dma_function[0]][dma_index[0]]
                dma_index[0] += 1
                return value
            if port == 0x94:
                return 0xFF
            if port == 0x96:
                return 0x70
            if 0x100 <= port <= 0x107:
                self.assertTrue(8 <= current[0] <= 15)
                return pos[(current[0] - 8) * 8 + port - 0x100]
            if port == 0x3FD:
                if (experiment or {}).get("ROM_DUMP") and len(output) < 8192:
                    self.assertEqual(pos[58:60], bytes([0x15, 0x27]))
                    return 0x20
                if buffer_dma:
                    self.assertEqual(
                        {k: bytes(v) for k, v in dma_regs.items()}, dma_original
                    )
                    self.assertTrue(dma_masked[0])
                self.assertEqual(bytes(pos), original)
                self.assertEqual(current[0], 0)
                return 0 if fault == "uart" else 0x20
            self.assertEqual(
                pos[58:60],
                bytes(
                    [
                        (experiment or {}).get("TEMP_POS2", 0x15),
                        (experiment or {}).get("TEMP_POS3", 0x2F),
                    ]
                ),
            )
            self.assertEqual(em.reg_read(x86.UC_X86_REG_EFLAGS) & 0x200, 0)
            if port == 0x3512:
                if fault == "second_reset_busy" and len(resets) == 2 and not pending[0]:
                    return 0x10
                if fault == "reset_busy" and not pending[0] and not resets:
                    return 0x32
                if fault == "reset_in_progress" and not pending[0] and not resets:
                    return 0x20
                if fault == "abort_timeout" and aborts:
                    return 0x20
                if fault == "pending_timeout":
                    return 0x20
                if fault == "reset_timeout" and resets:
                    return 0x10
                if fault == "no_word" and interrupted[0]:
                    return 0x10
                if fault == "command_full" and command:
                    return 4
                if (
                    fault in ("no_irq", "query_abort_timeout", "abort_busy")
                    and len(cmds)
                    and not aborts
                ):
                    return 0x30 if fault == "abort_busy" else 0x20
                if fault == "query_abort_timeout" and aborts:
                    return 0x20
                if accepting[0]:
                    if fault == "busy_lost":
                        return 0
                    if fault == "first_full":
                        return 0x14
                    return 0x10
                if pending[0]:
                    return (
                        (0x41 if not interrupted[0] else 0)
                        | (8 if words else 0)
                        | (0x10 if isr[0] == 0xEA else 0)
                    )
                return 0
            if port == 0x3513:
                self.assertTrue(pending[0])
                interrupted[0] = True
                return 0xEB if fault == "transfer" else isr[0]
            if port == 0x3510:
                self.assertEqual(size, 2)
                self.assertTrue(words)
                return words.pop(0)
            self.fail(f"unexpected read {port:x}")

        def pout(em, port, size, val, data):
            if port == 0x3F8:
                output.append(val)
                return
            port_writes.append((port, val))
            self.assertEqual(em.reg_read(x86.UC_X86_REG_EFLAGS) & 0x200, 0)
            if port == 0x18:
                self.assertTrue(buffer_dma)
                self.assertEqual(size, 1)
                self.assertIn(val, (0x35, 0x55, 0x75, 0x25, 0x45, 0x95, 0xA5))
                if val in (0x95, 0xA5):
                    dma_masked[0] = val == 0x95
                else:
                    dma_function[0] = val
                    dma_index[0] = 0
                return
            if port == 0x1A:
                self.assertTrue(dma_masked[0])
                key = {0x25: 0x35, 0x45: 0x55, 0x75: 0x75}[dma_function[0]]
                dma_regs[key][dma_index[0]] = val
                dma_index[0] += 1
                return
            if port == 0x96:
                current[0] = val
                return
            if port in (0x102, 0x103):
                self.assertEqual(current[0], 15)
                pos[56 + port - 0x100] = val
                return
            self.assertEqual(current[0], 0)
            if port == 0x3512 and buffer_dma:
                self.assertIn(val, (0, 2))
                if val == 2:
                    self.assertFalse(dma_masked[0])
                    self.assertEqual(bytes(dma_regs[0x35]), b"\0\0\2")
                    self.assertEqual(bytes(dma_regs[0x55]), bytes([0xFF, blocks - 1]))
                    self.assertEqual(
                        dma_regs[0x75][0], 0x4C if buffer_dma == 1 else 0x44
                    )
                    dma_transfers.append(val)
                    if fault != "dma_timeout":
                        if buffer_dma == 1:
                            em.mem_write(0x20000, sector)
                        else:
                            self.assertEqual(
                                bytes(em.mem_read(0x20000, blocks * 512)), sector
                            )
                        dma_regs[0x35][:] = (0x20000 + blocks * 512).to_bytes(
                            3, "little"
                        )
                        dma_regs[0x55][:] = b"\xff\xff"
                        isr[0] = 0xE1
                        pending[0] = True
                        interrupted[0] = False
                        words.extend([0x01F1 if buffer_dma == 1 else 0x01F0])
                return
            if port == 0x3512:
                if (experiment or {}).get("ENABLE_IRQ"):
                    self.assertIn(val, (0, 1))
                    return
                self.assertTrue(hard_reset)
                self.assertEqual(size, 1)
                self.assertEqual(val, 0x80 if len(resets) % 2 == 0 else 0)
                resets.append(val)
                if val == 0:
                    pending[0] = True
                    interrupted[0] = False
                    isr[0] = 0xEA
                    words.append(0x0100)
                return
            if port == 0x3513:
                if val == 0xE4:
                    self.assertTrue(
                        reset or (experiment or {}).get("SECOND_SOFT_RESET")
                    )
                    self.assertFalse(pending[0])
                    resets.append(val)
                    pending[0] = True
                    interrupted[0] = False
                    isr[0] = 0xEA
                    words.append(0x0100)
                elif val == (0xE3 if read_probe == 3 else 3):
                    self.assertTrue(
                        read_probe or (experiment or {}).get("TIMEOUT_ABORT")
                    )
                    if (experiment or {}).get("TIMEOUT_ABORT"):
                        words.clear()
                    else:
                        self.assertEqual(isr[0], 0xEB if read_probe == 3 else 0x0B)
                    aborts.append(val)
                    pending[0] = True
                    interrupted[0] = False
                    isr[0] = 0xE9 if read_probe == 3 else 9
                    words.extend([0x0701, 0x0904, 0, 1, 0, 0, 0])
                elif val & 15 == 2:
                    self.assertEqual(val, (isr[0] & 0xE0) | 2)
                    self.assertFalse(words)
                    acks.append(val)
                    pending[0] = False
                    interrupted[0] = False
                else:
                    self.assertIn(val, (1, 0x21, 0xE1))
                    self.assertFalse(pending[0])
                    command.clear()
                    accepting[0] = True
                return
            self.assertEqual(port, 0x3510)
            self.assertEqual(size, 2)
            command.append(val)
            if len(command) == (4 if verify or read_probe == 1 else 2):
                if read_probe:
                    self.assertEqual(
                        command,
                        [0x4201, 1, 0, 0]
                        if read_probe == 1
                        else [0x06F0 if buffer_dma == 2 else 0x06F1, blocks]
                        if read_probe == 3
                        else [0x0615, 1],
                    )
                elif verify:
                    self.assertEqual(
                        command, [0x4600 | nondata_cmd, int(nondata_cmd == 3), 0, 0]
                    )
                else:
                    self.assertIn(
                        command[0],
                        (0x0600 | info_cmd, 0x0620 | info_cmd, 0x06E0 | info_cmd),
                    )
                    self.assertEqual(command[1], 6 if info_cmd == 18 else 0)
                accepting[0] = False
                cmds.append(tuple(command))
                dev = command[0] & 0xE0
                isr[0] = dev | 1
                pending[0] = True
                interrupted[0] = False
                if adapter and info_cmd == 18 and fault == "wrap_precheck":
                    isr[0] = 0xEC
                    words.extend([0x07F2, 0x0C00, 0, 0x001E, 6, 0, 0])
                elif read_probe and (
                    buffer_dma
                    and fault != "buffer_reject"
                    or fault in ("data_ready", "abort_timeout")
                ):
                    isr[0] = dev | 0x0B
                else:
                    words.extend([0x0609 | dev, 0, 0x1234, 1, 1000, 0x2008])

        m.hook_add(uc.UC_HOOK_INSN, pin, None, 1, 0, x86.UC_X86_INS_IN)
        m.hook_add(uc.UC_HOOK_INSN, pout, None, 1, 0, x86.UC_X86_INS_OUT)
        m.hook_add(
            uc.UC_HOOK_CODE, lambda em, a, s, d: em.emu_stop() if a == 0xF0100 else None
        )
        m.emu_start(0xF49, 0, count=12000000)
        for k, v in regs.items():
            self.assertEqual(
                m.reg_read(getattr(x86, "UC_X86_REG_" + k)),
                0xF000 if k == "CS" else v + 4 if k == "ESP" else v,
                k,
            )
        self.assertEqual(m.reg_read(x86.UC_X86_REG_IP), 0x100)
        self.assertEqual(bytes(pos), original)
        self.assertEqual(current[0], 0)
        if fault == "uart":
            self.assertEqual(output, b"")
            return
        if (experiment or {}).get("ROM_DUMP") and fault != "inventory":
            self.assertEqual(output[:8192], rom_fixture)
            del output[:8192]
        self.assertEqual(
            len(output), (202 + blocks * 512 * buffer_output) if buffer_dma else 194
        )
        if buffer_dma:
            if fault not in ("inventory", "buffer_reject"):
                self.assertEqual(output[194:200], b"\x50\x34\x12\x34\x12\x40")
                self.assertEqual(
                    output[200:202],
                    bytes([0xFF, blocks - 1])
                    if fault == "dma_timeout"
                    else b"\xff\xff",
                )
                self.assertEqual(dma_transfers, [2])
            if fault not in ("dma_timeout", "inventory", "buffer_reject"):
                self.assertEqual(output[202:], sector if buffer_output else b"")
            if fault == "buffer_reject":
                self.assertEqual(dma_transfers, [])
            del output[194:]
        self.assertEqual(output[:4], b"ESI1")
        if fault == "inventory":
            self.assertTrue(all(p == 0x96 for p, v in port_writes))
            return
        if fault == "irq_unmasked":
            self.assertTrue(all(p == 0x96 for p, v in port_writes))
            self.assertEqual(cmds, [])
            return bytes(output)
        self.assertEqual(output[191:], bytes([0x14, 0x27, 0]))
        if hard_reset and fault != "inventory":
            self.assertEqual(
                resets,
                [0x80, 0, 0xE4]
                if (experiment or {}).get("SECOND_SOFT_RESET")
                and fault != "second_reset_busy"
                else [0x80, 0]
                * (
                    1
                    if fault in ("reset_timeout", "second_reset_busy")
                    else (experiment or {}).get("RESET_COUNT", 1)
                ),
            )
        if experiment:
            if experiment.get("ROM_DUMP"):
                self.assertEqual(cmds, [])
                self.assertEqual(acks, [])
                self.assertEqual(output[71], 255)
                self.assertTrue(all(p in (0x96, 0x102, 0x103) for p, v in port_writes))
                return bytes(output)
            if experiment.get("ENABLE_IRQ"):
                self.assertEqual([v for p, v in port_writes if p == 0x3512], [1, 0])
            if experiment.get("TIMEOUT_ABORT") and fault in (
                "no_irq",
                "query_abort_timeout",
                "abort_busy",
            ):
                self.assertEqual(cmds, [(0x0609, 0)])
                self.assertEqual(output[111], 4)
                self.assertEqual(output[114], 0x30 if fault == "abort_busy" else 0x20)
                self.assertEqual(aborts, [] if fault == "abort_busy" else [3])
                self.assertEqual(
                    output[151],
                    2
                    if fault == "abort_busy"
                    else 4
                    if fault == "query_abort_timeout"
                    else 0,
                )
                if fault == "no_irq":
                    self.assertEqual(output[153], 9)
            elif fault == "second_reset_busy":
                self.assertEqual(cmds, [])
                self.assertEqual(output[111], 2)
                self.assertEqual(output[151], 255)
            elif fault == "reset_timeout":
                self.assertEqual(cmds, [])
                self.assertEqual(output[111], 4)
                self.assertEqual(output[151], 255)
            elif fault in ("busy_lost", "first_full"):
                self.assertEqual(cmds, [])
                self.assertEqual(
                    output[151 if experiment.get("RESET_THEN_QUERY") else 111], 8
                )
            else:
                self.assertEqual(cmds, [(0x0609, 0)] if query else [])
                self.assertEqual(
                    output[151 if experiment.get("RESET_THEN_QUERY") else 111], 0
                )
            return bytes(output)
        if adapter:
            self.assertEqual(cmds, [(0x06E0 | info_cmd, 6 if info_cmd == 18 else 0)])
            self.assertEqual(acks, [0xE2] if fault == "no_irq" else [0xE2, 0xE2])
            self.assertEqual(output[111], 4 if fault == "no_irq" else 0)
            if fault == "wrap_precheck":
                self.assertEqual(output[113], 0xEC)
                self.assertEqual(output[121:125], bytes.fromhex("00 00 1e 00"))
            self.assertEqual(output[151], 255)
            return
        if read_probe:
            self.assertEqual(
                cmds,
                [(0x4201, 1, 0, 0)]
                if read_probe == 1
                else [(0x06F0 if buffer_dma == 2 else 0x06F1, blocks)]
                if read_probe == 3
                else [(0x0615, 1)],
            )
            ready = (
                buffer_dma
                and fault != "buffer_reject"
                or fault in ("data_ready", "abort_timeout")
            )
            self.assertEqual(output[111], 5 if ready else 0)
            self.assertEqual(
                output[151], 4 if fault == "abort_timeout" else 0 if ready else 255
            )
            self.assertEqual(
                aborts,
                [0xE3 if read_probe == 3 else 3]
                if ready and (not buffer_dma or fault == "dma_timeout")
                else [],
            )
            self.assertEqual(
                acks,
                [0xE2]
                if fault == "abort_timeout"
                else [0xE2, 0xE2 if read_probe == 3 else 2],
            )
            return
        if fault == "pending_timeout":
            self.assertEqual(output[71], 4)
            self.assertEqual(acks, [])
        elif fault == "reset_timeout":
            self.assertEqual(output[111], 4)
            self.assertEqual(acks, [0xE2])
        elif fault in ("no_word", "bad_count", "transfer"):
            self.assertEqual(
                output[71], {"no_word": 7, "bad_count": 6, "transfer": 5}[fault]
            )
            self.assertEqual(acks, [])
        elif fault in ("command_full", "no_irq"):
            self.assertEqual(output[111], 3 if fault == "command_full" else 4)
            self.assertEqual(acks, [0xE2])
        else:
            self.assertEqual(output[71], 0)
            self.assertEqual(
                acks,
                [0xE2, 2]
                if verify
                else [0xE2, 2, 0x22]
                if query
                else [0xE2, 0xE2]
                if reset or hard_reset
                else [0xE2],
            )
            self.assertEqual(
                cmds,
                [(0x4600 | nondata_cmd, int(nondata_cmd == 3), 0, 0)]
                if verify
                else [(0x0600 | info_cmd, 0), (0x0620 | info_cmd, 0)]
                if query
                else [],
            )
            if query:
                self.assertEqual(output[111], 0)
                self.assertEqual(output[151], 255 if verify else 0)

    def test_init_profiles(self):
        import sys

        sys.path.insert(0, "tools/ps2_basic")
        from esdi_init_profiles import PROFILES, definitions

        for name in PROFILES:
            if name == "baseline":
                continue
            defs = definitions(name)
            if "SETTLE_POLLS" in defs:
                defs["SETTLE_POLLS"] = 20
            if "QUIET_SETTLE" in defs:
                defs["QUIET_SETTLE"] = 20
            with self.subTest(profile=name):
                self.emulate(
                    query=bool(defs["QUERY"]),
                    reset=bool(defs.get("SOFT_RESET")),
                    hard_reset=bool(defs.get("HARD_RESET")),
                    experiment=defs,
                )

    def test_timeout_abort_and_irq_cleanup(self):
        for irq in (0, 1):
            for fault in ("no_irq", "query_abort_timeout", "abort_busy"):
                with self.subTest(irq=irq, fault=fault):
                    self.emulate(
                        query=True,
                        fault=fault,
                        experiment={
                            "DEVICE_ZERO_ONLY": 1,
                            "TIMEOUT_ABORT": 1,
                            "ENABLE_IRQ": irq,
                        },
                    )

    def test_irq_comparison_refuses_unmasked_irq14(self):
        self.emulate(
            query=True,
            fault="irq_unmasked",
            experiment={
                "DEVICE_ZERO_ONLY": 1,
                "TIMEOUT_ABORT": 1,
                "ENABLE_IRQ": 1,
            },
        )

    def test_strict_handshake_faults(self):
        for fault in ("busy_lost", "first_full"):
            with self.subTest(fault=fault):
                self.emulate(
                    query=True,
                    fault=fault,
                    experiment={"STRICT_HANDSHAKE": 1, "DEVICE_ZERO_ONLY": 1},
                )

    def test_combined_reset_timeout_never_queries(self):
        self.emulate(
            query=True,
            hard_reset=True,
            fault="reset_timeout",
            experiment={
                "RESET_THEN_QUERY": 1,
                "DEVICE_ZERO_ONLY": 1,
                "BIOS_RESET_PULSE": 1,
            },
        )

    def test_combined_soft_reset_refuses_busy(self):
        self.emulate(
            query=True,
            hard_reset=True,
            fault="second_reset_busy",
            experiment={
                "RESET_THEN_QUERY": 1,
                "DEVICE_ZERO_ONLY": 1,
                "RESET_COUNT": 2,
                "SECOND_SOFT_RESET": 1,
                "BIOS_RESET_PULSE": 1,
            },
        )

    def test_reset_completion(self):
        self.emulate()

    def test_configuration_commands(self):
        self.emulate(query=True)

    def test_inventory_guard(self):
        self.emulate(query=True, fault="inventory")

    def test_status_timeout(self):
        self.emulate(fault="no_word")

    def test_bad_word_count(self):
        self.emulate(fault="bad_count")

    def test_transfer_ready_no_eoi(self):
        self.emulate(fault="transfer")

    def test_command_timeout(self):
        self.emulate(query=True, fault="command_full")

    def test_completion_timeout(self):
        self.emulate(query=True, fault="no_irq")

    def test_uart_timeout(self):
        self.emulate(fault="uart")

    def test_device_status_commands(self):
        self.emulate(query=True, info_cmd=8)

    def test_soft_reset(self):
        self.emulate(reset=True)

    def test_soft_reset_timeout(self):
        self.emulate(reset=True, fault="reset_timeout")

    def test_pending_timeout(self):
        self.emulate(wait=True, fault="pending_timeout")

    def test_read_verify_command(self):
        self.emulate(query=True, verify=True)

    def test_read_probe(self):
        self.emulate(query=True, read_probe=1)

    def test_read_probe_data_ready_aborts(self):
        self.emulate(query=True, read_probe=1, fault="data_ready")

    def test_header_probe_data_ready_aborts(self):
        self.emulate(query=True, read_probe=2, fault="data_ready")

    def test_read_probe_abort_timeout(self):
        self.emulate(query=True, read_probe=1, fault="abort_timeout")

    def test_adapter_configuration(self):
        self.emulate(query=True, adapter=True)

    def test_seek_zero_command(self):
        self.emulate(query=True, verify=True, nondata_cmd=5)

    def test_translate_zero_command(self):
        self.emulate(query=True, verify=True, nondata_cmd=11)

    def test_hardware_reset(self):
        self.emulate(hard_reset=True)

    def test_hardware_reset_timeout(self):
        self.emulate(hard_reset=True, fault="reset_timeout")

    def test_hardware_reset_inventory_guard(self):
        self.emulate(hard_reset=True, fault="inventory")

    def test_soft_reset_cancels_pending_command(self):
        self.emulate(reset=True, fault="reset_in_progress")

    def test_adapter_wrap(self):
        self.emulate(query=True, adapter=True, info_cmd=18)

    def test_adapter_diagnostic_status(self):
        self.emulate(query=True, adapter=True, info_cmd=20)

    def test_adapter_wrap_timeout(self):
        self.emulate(query=True, adapter=True, info_cmd=18, fault="no_irq")

    def test_adapter_wrap_precheck_is_retained(self):
        self.emulate(query=True, adapter=True, info_cmd=18, fault="wrap_precheck")

    def test_diagnostic_build_guards(self):
        with tempfile.TemporaryDirectory() as d:
            for command, adapter in [(18, 0), (20, 0), (19, 1)]:
                with self.subTest(command=command, adapter=adapter):
                    result = subprocess.run(
                        [
                            "nasm",
                            "-f",
                            "bin",
                            "-DQUERY=1",
                            f"-DINFO_CMD={command}",
                            f"-DADAPTER_ONLY={adapter}",
                            "tools/ps2_basic/esdi_info.asm",
                            "-o",
                            str(Path(d) / "code.bin"),
                        ],
                        capture_output=True,
                    )
                    self.assertNotEqual(result.returncode, 0)

    def test_buffer_read_probe(self):
        self.emulate(query=True, read_probe=3)

    def test_buffer_read_abort(self):
        self.emulate(query=True, read_probe=3, fault="data_ready")

    def test_buffer_read_abort_timeout(self):
        self.emulate(query=True, read_probe=3, fault="abort_timeout")

    def test_hardware_reset_clears_busy_without_dma(self):
        self.emulate(hard_reset=True, fault="reset_busy")

    def test_buffer_dma_read(self):
        self.emulate(query=True, read_probe=3, buffer_dma=1)

    def test_buffer_dma_write(self):
        self.emulate(query=True, read_probe=3, buffer_dma=2)

    def test_buffer_dma_timeout_restores_then_aborts(self):
        self.emulate(query=True, read_probe=3, buffer_dma=1, fault="dma_timeout")

    def test_buffer_dma_refuses_enabled_other_adapter(self):
        self.emulate(query=True, read_probe=3, buffer_dma=1, fault="inventory")

    def test_buffer_dma_uart_timeout_still_restores(self):
        self.emulate(query=True, read_probe=3, buffer_dma=1, fault="uart")

    def test_buffer_dma_rejection_never_enables_dma(self):
        self.emulate(query=True, read_probe=3, buffer_dma=1, fault="buffer_reject")

    def test_full_buffer_read(self):
        self.emulate(query=True, read_probe=3, buffer_dma=1, blocks=32)

    def test_full_buffer_write_no_serial_dump(self):
        self.emulate(
            query=True, read_probe=3, buffer_dma=2, blocks=32, buffer_output=False
        )

    def test_full_buffer_timeout_cleanup(self):
        self.emulate(
            query=True, read_probe=3, buffer_dma=1, blocks=32, fault="dma_timeout"
        )
