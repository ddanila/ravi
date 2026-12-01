"""Exercise the experimental firmware Adapter/A through 86Box MCA I/O."""

import argparse
import os
import subprocess
import tempfile
import time
from pathlib import Path

from rehearse import CONFIG

from ravi.backends.ps2.automation import Automation


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--emulator", type=Path, required=True)
    parser.add_argument("--roms", type=Path, required=True)
    parser.add_argument("--log", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="esdi-mca-vm-") as directory:
        vm = Path(directory)
        (vm / "86box.cfg").write_text(
            CONFIG + "\n[Storage controllers]\nhdc_1 = esdi_firmware_mca\n"
        )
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
                        a.command("quit")
                    finally:
                        a.close()
                finally:
                    if proc.poll() is None:
                        proc.terminate()


if __name__ == "__main__":
    main()
