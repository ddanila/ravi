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


def verify_config(automation, fault):
    # Reset completion precedes the firmware’s drive initialization window.
    automation.command("step 4000")
    wait_status(automation, 0x7D, 0)
    automation.command("iow 0x3513 1 1")
    for word in (0x0609, 0):
        wait_status(automation, 4, 0)
        automation.command(f"iow 0x3510 2 {word:#x}")
    wait_status(automation, 1, 1)
    isr = read_port(automation, 0x3513)
    words = []
    for _ in range(7 if fault else 6):
        wait_status(automation, 8, 8)
        words.append(read_port(automation, 0x3510, 2))
    expected = [0x0709, 0x0C00, 0x1816, 0x0141, 0, 0, 0xC3C4]
    if not fault:
        expected = [0x0609, 0x0004, 0x2800, 0x0002, 0x0247, 0x2307]
    if isr != (0x0C if fault else 1) or words != expected:
        raise RuntimeError(
            f"Unexpected configuration response: ISR={isr:02x} words={words!r}"
        )
    automation.command("iow 0x3513 1 2")
    print(f"Get Configuration ISR={isr:02x}", *(f"{word:04x}" for word in words))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--emulator", type=Path, required=True)
    parser.add_argument("--roms", type=Path, required=True)
    parser.add_argument("--log", type=Path, required=True)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--config-fault", action="store_true")
    modes.add_argument("--config-healthy", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="esdi-mca-vm-") as directory:
        vm = Path(directory)
        config = CONFIG + "\n[Storage controllers]\nhdc_1 = esdi_firmware_mca\n"
        if args.config_fault or args.config_healthy:
            disk = vm / "fault-drive.img"
            with disk.open("wb") as stream:
                stream.truncate(583 * 7 * 35 * 512)
            config += f"""
[Hard disks]
hdd_01_parameters = 35, 7, 583, 1, esdi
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
                        if args.config_fault or args.config_healthy:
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
                        if args.config_fault or args.config_healthy:
                            verify_config(a, args.config_fault)
                        a.command("quit")
                    finally:
                        a.close()
                finally:
                    if proc.poll() is None:
                        proc.terminate()


if __name__ == "__main__":
    main()
