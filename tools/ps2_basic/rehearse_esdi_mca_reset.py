"""Exercise the experimental firmware Adapter/A through 86Box MCA I/O."""

import argparse
import os
import subprocess
import tempfile
import time
from pathlib import Path

from rehearse import CONFIG

from ravi.backends.ps2.automation import Automation


def read_port(automation, port, width=1):
    return automation.command(f"ior {port:#x} {width}")["values"][0]


def wait_status(automation, mask, value, limit=2000):
    for _ in range(limit):
        status = read_port(automation, 0x3512)
        if status & mask == value:
            return status
        automation.command("step 1")
    raise RuntimeError(f"ESDI status timed out at {status:02x}")


def submit_command(automation, attention, words):
    wait_status(automation, 0x7D, 0)
    automation.command(f"iow 0x3513 1 {attention:#x}")
    for word in words:
        wait_status(automation, 0x14, 0x10)
        automation.command(f"iow 0x3510 2 {word:#x}")


def verify_wrap(automation):
    automation.command("step 4000")
    submit_command(automation, 0xE1, (0x06F2, 6))
    wait_status(automation, 1, 1)
    isr = read_port(automation, 0x3513)
    words = []
    for _ in range(7):
        wait_status(automation, 8, 8)
        words.append(read_port(automation, 0x3510, 2))
    if isr != 0xE1 or words != [0x07F2, 0x0100, 0, 0, 6, 0, 0]:
        raise RuntimeError(f"Unexpected wrap result: ISR={isr:02x} words={words!r}")
    automation.command("iow 0x3513 1 0xe2")
    print("IBM firmware adapter wrap passed")


def verify_config(automation, fault, formatted=False):
    # Reset completion precedes the firmware’s drive initialization window.
    automation.command("step 4000")
    submit_command(automation, 1, (0x0609, 0))
    wait_status(automation, 1, 1)
    isr = read_port(automation, 0x3513)
    words = []
    for _ in range(7 if fault else 6):
        wait_status(automation, 8, 8)
        words.append(read_port(automation, 0x3510, 2))
    expected = [0x0709, 0x0C00, 0x1816, 0x0141, 0, 0, 0xC3C4]
    if not fault:
        expected = [0x0609, 0x000C, 0x2800, 0x0002, 0x0247, 0x2307]
    if formatted:
        expected = [0x0609, 0x120C, 0x0000, 0x0002, 0x0247, 0x2307]
    if isr != (0x0C if fault else 1) or words != expected:
        raise RuntimeError(
            f"Unexpected configuration response: ISR={isr:02x} words={words!r}"
        )
    automation.command("iow 0x3513 1 2")
    print(f"Get Configuration ISR={isr:02x}", *(f"{word:04x}" for word in words))


def verify_format_interlock(automation):
    automation.command("step 4000")
    submit_command(automation, 1, (0x0616, 0))
    wait_status(automation, 1, 1)
    isr = read_port(automation, 0x3513)
    words = []
    for _ in range(7):
        wait_status(automation, 8, 8)
        words.append(read_port(automation, 0x3510, 2))
    if isr != 0x0E or words != [0x0716, 0x0E07, 0, 0, 0, 0, 0]:
        raise RuntimeError(f"Unexpected format interlock response: {isr:02x} {words!r}")
    print(f"Unprepared Format Unit ISR={isr:02x}", *(f"{word:04x}" for word in words))
    automation.command("iow 0x3513 1 2")
    submit_command(automation, 1, (0x0617, 0x55AA))
    wait_status(automation, 1, 1)
    isr = read_port(automation, 0x3513)
    words = []
    for _ in range(7):
        wait_status(automation, 8, 8)
        words.append(read_port(automation, 0x3510, 2))
    if isr != 1 or words != [0x0717, 0x0100, 0, 0, 0, 0, 0]:
        raise RuntimeError(f"Unexpected Format Prepare response: {isr:02x} {words!r}")
    automation.command("iow 0x3513 1 2")
    print("IBM firmware accepted Format Prepare")


def verify_diagnostic_ecc(automation):
    automation.command("step 4000")
    for selector, corrected in ((4, 0), (3, 4)):
        for opcode, argument in ((0x12, selector), (0x14, 0)):
            submit_command(automation, 1, (0x0600 | opcode, argument))
            wait_status(automation, 1, 1, limit=12000)
            isr = read_port(automation, 0x3513)
            words = []
            for _ in range(7):
                wait_status(automation, 8, 8)
                words.append(read_port(automation, 0x3510, 2))
            expected = [0x0700 | opcode, 0x0100, 0x1900, 0, selector, 0, corrected]
            if isr != 1 or words != expected:
                raise RuntimeError(
                    f"IBM diagnostic {selector}, command {opcode:02x}: {isr:02x} {words!r}"
                )
            automation.command("iow 0x3513 1 2")
        print(f"IBM firmware diagnostic {selector} passed")


# The 579 user cylinders have 227 logical sectors after spare slots.
FORMAT_MARKERS = (0, 35, 2450, 24500, 122500, 131071, 131432)
FORMAT_GUARD = 141311


def verify_format_unit(automation):
    verify_format_interlock(automation)
    submit_command(automation, 1, (0x0616, 0))
    for _ in range(24):
        automation.command("step 20000")
        if read_port(automation, 0x3512) & 1:
            break
    else:
        raise RuntimeError("Format Unit did not reach a terminal status")
    isr = read_port(automation, 0x3513)
    words = []
    for _ in range(7):
        wait_status(automation, 8, 8)
        words.append(read_port(automation, 0x3510, 2))
    if isr != 1 or words[:2] != [0x0716, 0x0100]:
        raise RuntimeError(f"Unexpected Format Unit response: {isr:02x} {words!r}")
    automation.command("iow 0x3513 1 2")
    print("IBM firmware completed Format Unit", *(f"{word:04x}" for word in words))


def verify_surface_pattern(automation, disk):
    verify_format_interlock(automation)
    submit_command(automation, 1, (0x0616, 0x0C00))
    automation.command("step 20000")
    with disk.open("rb") as stream:
        first_sector = stream.read(512)
    patterns = tuple(bytes([pattern]) * 512 for pattern in (0x44, 0x22, 0x11, 0x88))
    if first_sector not in patterns:
        raise RuntimeError("IBM surface analysis did not write its pattern to RBA 0")
    print(f"IBM surface analysis wrote pattern {first_sector[0]:02x} to RBA 0")


def verify_pos(automation, slot):
    automation.command("step 4000")
    for pos2, pos3 in ((0x15, 0x2F), (0x55, 0x1F)):
        submit_command(automation, 0xE1, (0x06EA, 0))
        wait_status(automation, 1, 1)
        isr = read_port(automation, 0x3513)
        words = []
        for _ in range(5):
            wait_status(automation, 8, 8)
            words.append(read_port(automation, 0x3510, 2))
        expected = [0x05EA, 0xFFDD, pos2 << 8 | pos3, 0xFFFF, 0xFFFF]
        if isr != 0xE1 or words != expected:
            raise RuntimeError(
                f"Unexpected POS response: ISR={isr:02x} words={words!r}"
            )
        automation.command("iow 0x3513 1 0xe2")
        print(f"Get POS ISR={isr:02x}", *(f"{word:04x}" for word in words))
        # Change the resource fields with the same card enabled and ROM hidden.
        if pos2 == 0x15:
            automation.command("step 1")
            automation.command(f"iow 0x96 1 {8 + slot}")
            automation.command("iow 0x103 1 0x1f")
            automation.command("iow 0x102 1 0x55")
            automation.command("iow 0x96 1 0")


SECTOR_PATTERN = bytes(range(256)) * 2


def sector_pattern(index):
    return bytes((value + index) & 0xFF for value in SECTOR_PATTERN)


def program_dma(automation, address, length, reading):
    automation.command("iow 0x18 1 0x95")
    for selector, values in (
        (0x25, address.to_bytes(3, "little")),
        (0x45, (length // 2 - 1).to_bytes(2, "little")),
        (0x75, bytes([0x4C if reading else 0x44])),
    ):
        automation.command(f"iow 0x18 1 {selector:#x}")
        for value in values:
            automation.command(f"iow 0x1a 1 {value:#x}")


def transfer_sector(automation, address, rba, reading, expected_isr=1, count=1):
    program_dma(automation, address, count * 512, reading)
    submit_command(automation, 1, (0x4201 if reading else 0x4602, count, rba, 0))
    wait_status(automation, 3, 3)
    isr = read_port(automation, 0x3513)
    if isr != 0x0B:
        raise RuntimeError(f"Unexpected disk transfer request: {isr:02x}")
    automation.command("iow 0x18 1 0xa5")
    automation.command("iow 0x3512 1 2")
    wait_status(automation, 1, 1)
    isr = read_port(automation, 0x3513)
    if isr != expected_isr:
        raise RuntimeError(f"Unexpected disk transfer completion: {isr:02x}")
    # Disk operations may publish a status block after raising the interrupt.
    automation.command("step 1")
    if read_port(automation, 0x3512) & 8:
        word = read_port(automation, 0x3510, 2)
        count = word >> 8
        if not 1 <= count <= 7:
            raise RuntimeError(f"Unexpected disk status length: {word:04x}")
        for _ in range(count - 1):
            wait_status(automation, 8, 8)
            read_port(automation, 0x3510, 2)
    automation.command("iow 0x3512 1 0")
    automation.command("iow 0x18 1 0x95")
    automation.command("iow 0x3513 1 2")


def verify_sector_read(automation, write=False, protected=False, count=1):
    automation.command("step 4000")
    address = 0x20000
    rba = 7 if write else 3
    if write:
        for index in range(count):
            automation.command(
                f"memw {address + index * 512:#x} {sector_pattern(index).hex()}"
            )
        transfer_sector(
            automation,
            address,
            rba,
            reading=False,
            expected_isr=0x0C if protected else 1,
            count=count,
        )
        if protected:
            print("Firmware rejected Write Data on a write-protected disk")
            return
    for offset in range(count):
        automation.command(f"memw {address + offset * 512:#x} {bytes(512).hex()}")
    transfer_sector(automation, address, rba, reading=True, count=count)
    data = automation.command(f"memr {address:#x} {count * 512}")["data"]
    expected = b"".join(sector_pattern(index) for index in range(count))
    if bytes.fromhex(data) != expected:
        raise RuntimeError("Read Data did not return the expected disk sector")
    print(
        f"Verified firmware {'Write and Read' if write else 'Read'} Data for {count} sector(s) from RBA {rba}"
    )


def verify_buffer_dma(automation):
    automation.command("step 4000")
    pattern = bytes((index ^ (index >> 8)) & 0xFF for index in range(16384))
    for offset in range(0, len(pattern), 512):
        automation.command(
            f"memw {0x20000 + offset:#x} {pattern[offset : offset + 512].hex()}"
        )
        automation.command(f"memw {0x24000 + offset:#x} {bytes(512).hex()}")
    for reading in (False, True):
        # Program the PS/2 extended DMA registers for channel 5.
        address = 0x24000 if reading else 0x20000
        program_dma(automation, address, len(pattern), reading)
        submit_command(automation, 0xE1, (0x06F1 if reading else 0x06F0, 32))
        wait_status(automation, 3, 3)
        isr = read_port(automation, 0x3513)
        if isr != 0xEB:
            raise RuntimeError(f"Unexpected transfer request ISR={isr:02x}")
        automation.command("iow 0x18 1 0xa5")
        automation.command("iow 0x3512 1 2")
        wait_status(automation, 1, 1)
        isr = read_port(automation, 0x3513)
        wait_status(automation, 8, 8)
        word = read_port(automation, 0x3510, 2)
        expected_command = 0xF1 if reading else 0xF0
        count = word >> 8
        if not 1 <= count <= 7:
            raise RuntimeError(f"Unexpected DMA status length: {word:04x}")
        detail = []
        for _ in range(count - 1):
            wait_status(automation, 8, 8)
            detail.append(read_port(automation, 0x3510, 2))
        if isr != 0xE1 or word & 0xFF != expected_command:
            raise RuntimeError(
                f"Unexpected DMA completion: {isr:02x}/{word:04x} {detail}"
            )
        automation.command("iow 0x3512 1 0")
        automation.command("iow 0x18 1 0x95")
        automation.command("iow 0x3513 1 0xe2")
    result = automation.command("memr 0x24000 16384")
    if bytes.fromhex(result["data"]) != pattern:
        raise RuntimeError("Adapter DMA round-trip changed the data")
    print("Verified 16 KiB adapter DMA write and read")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--emulator", type=Path, required=True)
    parser.add_argument("--roms", type=Path, required=True)
    parser.add_argument("--log", type=Path, required=True)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--config-fault", action="store_true")
    modes.add_argument("--config-healthy", action="store_true")
    modes.add_argument("--config-formatted", action="store_true")
    modes.add_argument("--diagnostic-ecc", action="store_true")
    modes.add_argument("--buffer-dma", action="store_true")
    modes.add_argument("--get-pos", action="store_true")
    modes.add_argument("--format-interlock", action="store_true")
    modes.add_argument("--format-unit", action="store_true")
    modes.add_argument("--format-surface-pattern", action="store_true")
    modes.add_argument("--wrap", action="store_true")
    modes.add_argument("--sector-read", action="store_true")
    modes.add_argument("--multi-read", type=int, choices=range(2, 129), metavar="COUNT")
    modes.add_argument("--sector-write", action="store_true")
    modes.add_argument("--multi-write", type=int, choices=range(2, 33), metavar="COUNT")
    parser.add_argument("--write-protected", action="store_true")
    args = parser.parse_args()
    writing = args.sector_write or bool(args.multi_write)
    formatting = (
        args.format_interlock or args.format_unit or args.format_surface_pattern
    )
    if args.write_protected and not args.sector_write:
        parser.error("--write-protected requires --sector-write")
    with tempfile.TemporaryDirectory(
        prefix="esdi-mca-vm-", dir=args.log.resolve().parent
    ) as directory:
        vm = Path(directory)
        config = CONFIG + "\n[Storage controllers]\nhdc_1 = esdi_firmware_mca\n"
        if (
            args.config_fault
            or args.config_healthy
            or args.config_formatted
            or args.diagnostic_ecc
            or formatting
            or args.sector_read
            or args.multi_read
            or writing
        ):
            disk = vm / "test-drive.img"
            with disk.open("wb") as stream:
                stream.truncate(583 * 7 * 35 * 512)
                if args.config_formatted:
                    # Header and spare count written by firmware Format Unit.
                    map_sector = bytearray(512)
                    map_sector[:8] = bytes.fromhex("53454312ffffff00")
                    map_sector[-1] = -sum(map_sector) & 255
                    stream.seek(580 * 7 * 35 * 512)
                    stream.write(map_sector)
                if args.format_unit:
                    for sector in (*FORMAT_MARKERS, FORMAT_GUARD):
                        stream.seek(sector * 512)
                        stream.write(bytes([0xA5]) * 512)
                if args.sector_read or args.multi_read:
                    stream.seek(3 * 512)
                    for index in range(args.multi_read or 1):
                        stream.write(sector_pattern(index))
            config += f"""
[Hard disks]
hdd_01_parameters = 35, 7, 583, {int(args.write_protected or not (writing or formatting or args.diagnostic_ecc))}, esdi
hdd_01_fn = {disk}
hdd_01_esdi_channel = 0
"""
        if args.config_fault:
            config += "\n[IBM ESDI Adapter/A (Firmware, Experimental) #1]\nmissing_complete = 1\n"
        (vm / "86box.cfg").write_text(config)
        with tempfile.TemporaryDirectory(prefix="esdi-socket-") as sockets:
            endpoint = Path(sockets) / "auto"
            command = [
                str(args.emulator.resolve()),
                "-P",
                str(vm),
                "-R",
                str(args.roms.resolve()),
                "--automation",
                "unix:" + str(endpoint),
                "--automation-hold",
                "--automation-seed",
                "1715",
            ]
            log = args.log
            with (
                log.open("w") as stream,
                subprocess.Popen(
                    command,
                    stdout=stream,
                    stderr=stream,
                    env=dict(os.environ, SDL_VIDEODRIVER="dummy"),
                ) as proc,
            ):
                try:
                    for _ in range(300):
                        if endpoint.exists():
                            break
                        if proc.poll() is not None:
                            raise RuntimeError(log.read_text())
                        time.sleep(0.1)
                    a = Automation(endpoint)
                    try:
                        if (
                            args.config_fault
                            or args.config_healthy
                            or args.config_formatted
                            or args.diagnostic_ecc
                            or args.buffer_dma
                            or args.get_pos
                            or args.wrap
                            or formatting
                            or args.sector_read
                            or args.multi_read
                            or writing
                        ):
                            a.command("step 10000")
                        for slot in range(8):
                            a.command(f"iow 0x96 1 {8 + slot}")
                            pos = a.command("ior 0x100 1 4")["values"]
                            if pos[:2] == [255, 221]:
                                break
                        else:
                            raise RuntimeError("ESDI card absent")
                        a.command("iow 0x103 1 0x2f")
                        a.command("iow 0x102 1 0x15")
                        a.command("iow 0x96 1 0")
                        a.command("iow 0x3512 1 0x80")
                        assert a.command("ior 0x3512 1")["values"][0] & 16
                        a.command("iow 0x3512 1 0")
                        for _ in range(2000):
                            a.command("step 1")
                            status = a.command("ior 0x3512 1")["values"][0]
                            if status & 1:
                                break
                        assert status & 9 == 9, hex(status)
                        isr = a.command("ior 0x3513 1")["values"][0]
                        word = a.command("ior 0x3510 2")["values"][0]
                        assert (isr, word) == (0xEA, 0x0100), (isr, word)
                        after_read = a.command("ior 0x3512 1")["values"][0]
                        assert after_read & 0x49 == 0x40, hex(after_read)
                        a.command("iow 0x3513 1 0xe2")
                        after_eoi = a.command("ior 0x3512 1")["values"][0]
                        assert not after_eoi & 0x49, hex(after_eoi)
                        print(
                            f"MCA slot {slot + 1}: BSR={status:02x} ISR={isr:02x} SIR={word:04x}"
                        )
                        if (
                            args.config_fault
                            or args.config_healthy
                            or args.config_formatted
                        ):
                            verify_config(a, args.config_fault, args.config_formatted)
                        if args.buffer_dma:
                            verify_buffer_dma(a)
                        if args.get_pos:
                            verify_pos(a, slot)
                        if args.diagnostic_ecc:
                            verify_diagnostic_ecc(a)
                        if args.format_surface_pattern:
                            verify_surface_pattern(a, disk)
                        if args.format_unit:
                            verify_format_unit(a)
                        if args.format_interlock:
                            verify_format_interlock(a)
                        if args.wrap:
                            verify_wrap(a)
                        if args.sector_read or writing or args.multi_read:
                            verify_sector_read(
                                a,
                                write=writing,
                                protected=args.write_protected,
                                count=args.multi_read or args.multi_write or 1,
                            )
                        a.command("quit")
                        proc.wait(timeout=10)
                        if args.format_unit:
                            with disk.open("rb") as stream:
                                for sector in FORMAT_MARKERS:
                                    stream.seek(sector * 512)
                                    if stream.read(512) != bytes(512):
                                        raise RuntimeError(
                                            f"Format left data at RBA {sector}"
                                        )
                                stream.seek(FORMAT_GUARD * 512)
                                if stream.read(512) != bytes([0xA5]) * 512:
                                    raise RuntimeError(
                                        "Format overwrote the guard sector"
                                    )
                            print(
                                "Verified formatted sectors and guard after VM shutdown"
                            )
                        if writing:
                            with disk.open("rb") as stream:
                                stream.seek(7 * 512)
                                count = args.multi_write or 1
                                expected = (
                                    bytes(512)
                                    if args.write_protected
                                    else b"".join(
                                        sector_pattern(index) for index in range(count)
                                    )
                                )
                                if stream.read(count * 512) != expected:
                                    raise RuntimeError(
                                        "Written data did not persist in the image"
                                    )
                            print(
                                f"Verified {count} sector(s) from RBA 7 after VM shutdown"
                            )
                    finally:
                        a.close()
                finally:
                    if proc.poll() is None:
                        proc.terminate()


if __name__ == "__main__":
    main()
