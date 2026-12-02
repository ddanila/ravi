"""Execute archived IBM BIOS code with explicit synthetic service/port contracts.

This is not an 8031 or IBM 0667 emulator. No serial devices or disk media writes.
Unknown BIOS services and port accesses fail closed. ROM hashes are enforced.
"""

import argparse
import hashlib
import json
from pathlib import Path

import unicorn as uc
from inspect_esdi_firmware import ARCHIVE_HASHES
from unicorn import x86_const as x86

BASE = 0xDC000
EBDA = 0x9FC00


def load_bios(directory):
    blobs = []
    for name in ("90X8970.BIN", "90X8969.BIN"):
        data = (directory / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != ARCHIVE_HASHES[name]:
            raise ValueError(f"Unexpected BIOS archive: {name}")
        blobs.append(data)
    return bytes(value for pair in zip(*blobs) for value in pair)


def machine(bios):
    m = uc.Uc(uc.UC_ARCH_X86, uc.UC_MODE_16)
    m.mem_map(0, 0x100000)
    m.mem_write(BASE, bios)
    m.reg_write(x86.UC_X86_REG_CS, BASE >> 4)
    m.reg_write(x86.UC_X86_REG_SS, 0x2000)
    m.reg_write(x86.UC_X86_REG_SP, 0xF000)
    return m


def get(m, name):
    return m.reg_read(getattr(x86, "UC_X86_REG_" + name))


def put(m, name, value):
    m.reg_write(getattr(x86, "UC_X86_REG_" + name), value)


def carry(m, failure):
    put(m, "EFLAGS", (get(m, "EFLAGS") & ~1) | int(failure))


def startup(bios, scenario="one-drive"):
    """Run actual option-ROM POST entry; substitute INT13 services, not POST code."""
    m = machine(bios)
    m.mem_write(0x40E, (EBDA >> 4).to_bytes(2, "little"))
    m.mem_write(0x4C, bytes.fromhex("59ec00f0"))
    m.mem_write(0x1D8, bytes.fromhex("e82600f0"))
    m.mem_write(0x2F000, bytes.fromhex("000100f0"))
    ports = {0x92: 0, 0x21: 0xFF, 0xA1: 0xFF}
    events = []
    sector_buffer = bytearray()
    returned = []

    def pin(em, port, size, data):
        if port not in ports or size != 1:
            raise ValueError(f"Unexpected POST input {port:x}/{size}")
        return ports[port]

    def pout(em, port, size, value, data):
        if port not in ports or size != 1:
            raise ValueError(f"Unexpected POST output {port:x}/{size}")
        ports[port] = value

    def interrupt(em, number, data):
        ax, bx, dx = get(em, "AX"), get(em, "BX"), get(em, "DX")
        ah, al, drive = ax >> 8, ax & 255, dx & 255
        address = get(em, "ES") * 16 + bx
        if number == 0x15 and ax == 0x8300:
            em.mem_write(address, b"\x80")  # complete BIOS interval event
            carry(em, False)
            return
        if number == 0x15 and ax == 0x2101:
            events.append({"post_error": bx})
            return
        if number == 0x10 and ah in (3, 0x13):
            if ah == 3:
                put(em, "DX", 0)
            return
        if number != 0x13:
            raise ValueError(f"Unexpected interrupt {number:x}, AX={ax:04x}")
        event = {"ax": f"{ax:04X}", "drive": f"{drive:02X}"}
        failure = False
        if ah == 0x0D:
            failure = scenario == "reset-fails"
        elif ax == 0x1C0C:
            em.mem_write(address, bytes.fromhex("060c0000ffdd1527ffff"))
        elif ax == 0x1C06:
            failure = scenario in ("wrap-1e", "wrap-fails")
            em.mem_write(EBDA + 0x84, bytes([0x1E if scenario == "wrap-1e" else 1]))
        elif ah == 0x0F:
            sector_buffer[:] = em.mem_read(address, al * 512)
        elif ah == 0x0E:
            if len(sector_buffer) != al * 512:
                raise ValueError("Read buffer without corresponding write")
            em.mem_write(address, bytes(sector_buffer))
        elif ah in (0x11, 0x04):
            failure = scenario == "config-invalid" or (
                drive == 0x81 and scenario != "two-drives"
            )
        else:
            raise ValueError(f"Unexpected INT13 AX={ax:04x}")
        event["carry"] = failure
        events.append(event)
        carry(em, failure)
        put(em, "AH", 0x20 if failure else 0)

    def code(em, address, size, data):
        if address == 0xF0100:
            returned.append(True)
            em.emu_stop()

    m.hook_add(uc.UC_HOOK_INSN, pin, None, 1, 0, x86.UC_X86_INS_IN)
    m.hook_add(uc.UC_HOOK_INSN, pout, None, 1, 0, x86.UC_X86_INS_OUT)
    m.hook_add(uc.UC_HOOK_INTR, interrupt)
    m.hook_add(uc.UC_HOOK_CODE, code)
    m.emu_start(BASE + 3, 0, count=2000000)
    if not returned:
        raise RuntimeError("BIOS POST exceeded instruction budget")
    return {
        "scenario": scenario,
        "events": events,
        "bda_disks": m.mem_read(0x475, 1)[0],
        "int13": bytes(m.mem_read(0x4C, 4)).hex(),
        "int76": bytes(m.mem_read(0x1D8, 4)).hex(),
        "ports": ports,
    }


def command_sender(bios, scenario="ready", words=(0x0609, 0)):
    """Run IBM's real 08A6h submission routine against a port-level contract."""
    m = machine(bios)
    put(m, "DS", 0x2000)
    put(m, "BP", 0x100)
    m.mem_write(0x20100, b"".join(w.to_bytes(2, "little") for w in words))
    m.mem_write(0x2F000, (0xFF00).to_bytes(2, "little"))
    accepted = []
    writes = []
    active = False
    polls = 0
    returned = []

    def pin(em, port, size, data):
        nonlocal polls
        if port != 0x3512 or size != 1:
            raise ValueError("Unexpected sender input")
        polls += 1
        if not active:
            return 0x10 if scenario == "initial-busy" else 0
        if scenario == "busy-never-asserts" or (scenario == "busy-lost" and accepted):
            return 0
        full = scenario == "cir-stuck" or (scenario == "cir-delayed" and polls < 8)
        return 0x10 | (4 if full else 0)

    def pout(em, port, size, value, data):
        nonlocal active
        writes.append([port, size, value])
        if port == 0x3512 and size == 1 and value == 1:
            return
        if port == 0x3513 and size == 1 and value == ((words[0] & 0xE0) | 1):
            active = True
            return
        if port == 0x3510 and size == 2 and active:
            accepted.append(value)
            return
        raise ValueError("Unexpected sender output")

    def code(em, address, size, data):
        if address == BASE + 0xFF00:
            returned.append(True)
            em.emu_stop()

    m.hook_add(uc.UC_HOOK_INSN, pin, None, 1, 0, x86.UC_X86_INS_IN)
    m.hook_add(uc.UC_HOOK_INSN, pout, None, 1, 0, x86.UC_X86_INS_OUT)
    m.hook_add(uc.UC_HOOK_CODE, code)
    m.emu_start(BASE + 0x8A6, 0, count=2000000)
    if not returned:
        raise RuntimeError("BIOS sender exceeded instruction budget")
    return {
        "scenario": scenario,
        "carry": bool(get(m, "EFLAGS") & 1),
        "words": accepted,
        "writes": writes,
        "status_polls": polls,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--bios-directory", type=Path)
    inputs.add_argument("--rom-file", type=Path, help="PC004 captured 8 KiB option ROM")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.rom_file:
        bios = args.rom_file.read_bytes()
        if (
            hashlib.sha256(bios).hexdigest()
            != "d69be6698bd90c196202c0c754d8b38871859b018b5f19c9332e773b4c7b9510"
        ):
            raise ValueError(
                "Unrecognized physical option ROM; lab entry points are revision-specific"
            )
    else:
        bios = load_bios(args.bios_directory)
    report = {
        "scope": "Actual x86 BIOS; synthetic INT13 services and controller ports; no 8031/drive emulation",
        "bios_sha256": hashlib.sha256(bios).hexdigest(),
        "unicorn_version": uc.__version__,
        "startup": [
            startup(bios, s)
            for s in (
                "one-drive",
                "two-drives",
                "config-invalid",
                "reset-fails",
                "wrap-1e",
                "wrap-fails",
            )
        ],
        "sender": [
            command_sender(bios, s)
            for s in (
                "ready",
                "cir-delayed",
                "cir-stuck",
                "initial-busy",
                "busy-never-asserts",
                "busy-lost",
            )
        ],
    }
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(
        f"Completed {len(report['startup'])} POST and {len(report['sender'])} sender scenarios"
    )


if __name__ == "__main__":
    main()
