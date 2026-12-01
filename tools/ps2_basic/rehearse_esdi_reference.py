"""Configure an isolated 86Box Model 80 with IBM's reference disk, then query BIOS.

Uses fresh NVRAM, a synthetic write-protected HDD, and writable copies of the
reference image. Never modifies the supplied image or connects to real hardware.
Requires the same AUTOMATION-enabled emulator as rehearse.py, NASM and mtools.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from rehearse import CONFIG, PIN

from ravi.backends.ps2.automation import Automation


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("emulator", "roms", "reference-image", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--firmware", action="store_true")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    vm = output / "vm"
    vm.mkdir()
    working = output / "reference-working.img"
    shutil.copyfile(args.reference_image, working)
    disk = vm / "synthetic.img"
    with disk.open("wb") as stream:
        stream.truncate(583 * 7 * 35 * 512)
    config = CONFIG.replace("[Floppy drives]", "[Floppy and CD-ROM drives]")
    controller = "esdi_firmware_mca" if args.firmware else "esdi_mca"
    config += f"""
[Storage controllers]
hdc_1 = {controller}

[Hard disks]
hdd_01_parameters = 35, 7, 583, 1, esdi
hdd_01_fn = {disk}
hdd_01_esdi_channel = 0
"""
    (vm / "86box.cfg").write_text(config)
    report = {
        "success": False,
        "hardware_executed": False,
        "controller": controller,
        "required_emulator_source_pin": None if args.firmware else PIN,
        "emulator_sha256": digest(args.emulator),
        "reference_sha256_before": digest(args.reference_image),
        "geometry": {
            "cylinders": 583,
            "heads": 7,
            "sectors": 35,
            "synthetic_fixture_not_measured_drive_geometry": True,
        },
    }
    with (
        tempfile.TemporaryDirectory(prefix="ravi-esdi-ref-") as temporary,
        (output / "emulator.log").open("w") as log,
        (output / "automation.jsonl").open("w") as events,
    ):
        endpoint = Path(temporary) / "socket"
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
        env = dict(os.environ)
        if not env.get("DISPLAY"):
            env.setdefault("SDL_VIDEODRIVER", "dummy")
        if not env.get("DISPLAY") and not env.get("QT_QPA_PLATFORM"):
            env["QT_QPA_PLATFORM"] = "offscreen"
        process = subprocess.Popen(
            command, stdout=log, stderr=subprocess.STDOUT, env=env
        )
        automation = None
        try:
            deadline = time.monotonic() + 30
            while not endpoint.exists():
                if process.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError("Emulator did not open its socket")
                time.sleep(0.05)
            automation = Automation(endpoint, events)
            report["machine"] = automation.command("info")
            if report["machine"]["machine"] != "ibmps2_m80_type1":
                raise RuntimeError("Wrong virtual machine")
            automation.command("fdd load 0 " + str(working))
            configured = False
            for index in range(80):
                automation.command("step 5000")
                screen = automation.screen()
                (output / f"setup-{index:02}.txt").write_text(screen)
                if "Automatic configuration complete" in screen:
                    configured = True
                    automation.key(0x1C)
                elif "Battery Error" in screen:
                    automation.key(0x42 if "Page  1" in screen else 0x1C)
                elif "Reference Diskette" in screen and "Press Enter" in screen:
                    if configured:
                        break
                    automation.key(0x1C)
                elif "F1" in screen or ("161" in screen and "KB OK" in screen):
                    automation.key(0x3B)
            else:
                raise RuntimeError(
                    "Reference configuration did not finish in 400 virtual seconds"
                )
            report["configured_state"] = {
                name: automation.command(f"memr {address} {size}")["data"]
                for name, address, size in (
                    ("int13", "0x4c", 4),
                    ("int76", "0x1d8", 4),
                    ("bda_disks", "0x475", 1),
                )
            }
            slots = []
            try:
                for slot in range(8):
                    automation.command(f"iow 0x96 1 {slot + 8}")
                    values = automation.command("ior 0x100 1 8")["values"]
                    slots.append({"slot": slot + 1, "pos": bytes(values).hex(" ")})
            finally:
                automation.command("iow 0x96 1 0")
            report["configured_slots"] = slots
            probe = output / "ESDIBIOS.COM"
            subprocess.run(
                [
                    "nasm",
                    "-f",
                    "bin",
                    str(Path(__file__).with_name("esdi_bios_probe.asm")),
                    "-o",
                    str(probe),
                ],
                check=True,
            )
            query_disk = output / "bios-query.img"
            shutil.copyfile(args.reference_image, query_disk)
            subprocess.run(
                ["mcopy", "-o", "-i", str(query_disk), str(probe), "::COMMAND.COM"],
                check=True,
            )
            automation.command("fdd load 0 " + str(query_disk))
            automation.command("reset hard")
            for _ in range(30):
                automation.command("step 5000")
                screen = automation.screen()
                if "1C0A" in screen and "ESDI read-only BIOS" in screen:
                    break
            else:
                raise RuntimeError("DOS probe did not finish in 150 virtual seconds")
            (output / "bios-query.txt").write_text(
                "\n".join(line.rstrip() for line in screen.splitlines()).rstrip() + "\n"
            )
            match = re.search(r"1C0A\s+((?:[0-9A-F]{4}\s+){5})", screen)
            if not match:
                raise RuntimeError("Missing configuration register result")
            registers = [int(value, 16) for value in match.group(1).split()]
            report["configuration_registers_ax_bx_cx_dx_flags"] = registers
            report["success"] = registers[0] >> 8 == 0 and not registers[4] & 1
            report["probe_sha256"] = digest(probe)
            report["reference_sha256_after"] = digest(args.reference_image)
            if report["reference_sha256_before"] != report["reference_sha256_after"]:
                raise RuntimeError("Source image changed")
        except Exception as error:
            report["error"] = str(error)
            raise
        finally:
            if automation:
                try:
                    automation.command("quit")
                finally:
                    automation.close()
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            (output / "result.json").write_text(json.dumps(report, indent=2) + "\n")
    if not report["success"]:
        raise RuntimeError("Virtual BIOS configuration query failed; inspect report")
    print(
        "Reference configuration and read-only BIOS query succeeded in the virtual machine"
    )


if __name__ == "__main__":
    main()
