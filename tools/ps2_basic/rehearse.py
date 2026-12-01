"""Cold-boot ROM BASIC rehearsal on Linux/macOS, using a local 86Box build.

Requires the pinned AUTOMATION-enabled emulator and user-supplied Type 1 ROMs.
No DOS image, guest memory injection, or host keyboard focus is used.
"""

import argparse
import hashlib
import json
import platform
import subprocess
import tempfile
import time
from pathlib import Path

from ravi.backends.ps2.automation import Automation, Serial
from ravi.backends.ps2.bootstrap import exact, install, legacy_upload
from ravi.backends.ps2.build import build
from ravi.transport import LoggedTransport

PIN = "ba20e1d55b25e524341dd79b3b44c03c6ab33c19"
CONFIG = """[General]
vid_renderer = qt_software
confirm_exit = 0

[Machine]
machine = ibmps2_m80_type1
cpu_family = i386dx
cpu_speed = 16000000
cpu_multi = 1
fpu_type = 387
mem_size = 2048
cpu_use_dynarec = 0
time_sync = disabled

[Video]
gfxcard = internal

[Input devices]
mouse_type = none

[Ports (COM & LPT)]
serial1_enabled = 1
serial1_device = automation
serial2_enabled = 0
lpt1_enabled = 0

[Floppy drives]
fdd_01_type = 35_2hd
fdd_02_type = none
"""


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--emulator", type=Path, required=True)
    parser.add_argument("--roms", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    vm = output / "vm"
    vm.mkdir()
    (vm / "86box.cfg").write_text(CONFIG)
    source = Path(__file__).parent
    report = {
        "success": False,
        "physical_qualification": False,
        "host": platform.platform(),
        "required_source_pin": PIN,
        "checks": [],
    }
    report["emulator_sha256"] = hashlib.sha256(args.emulator.read_bytes()).hexdigest()
    report["roms"] = {
        name: hashlib.sha256(
            (args.roms / "machines/ibmps2_m80" / name).read_bytes()
        ).hexdigest()
        for name in ("72X7550.BIN", "72X7553.BIN", "72X7556.BIN", "72X7559.BIN")
    }
    with (
        tempfile.TemporaryDirectory(prefix="ravi-ps2-") as temporary,
        (output / "emulator.log").open("w") as log,
    ):
        endpoint = Path(temporary) / "automation.sock"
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
        process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
        automation = None
        try:
            deadline = time.monotonic() + 30
            while not endpoint.exists():
                if process.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError("Emulator did not open its automation socket")
                time.sleep(0.05)
            with (
                (output / "automation.jsonl").open("w") as events,
                (output / "rx.bin").open("wb") as rx,
                (output / "tx.bin").open("wb") as tx,
            ):
                automation = Automation(endpoint, events)
                report["machine"] = automation.command("info")
                if report["machine"]["machine"] != "ibmps2_m80_type1":
                    raise RuntimeError("Wrong emulated machine")
                automation.command("step 30000")
                for _ in range(3):
                    if "62940 Bytes free" in automation.screen():
                        break
                    automation.key(0x3B)
                    automation.command("step 10000")
                screen = automation.screen()
                (output / "boot.txt").write_text(screen)
                if "62940 Bytes free" not in screen:
                    raise RuntimeError("ROM BASIC did not appear; see boot.txt")
                automation.command("screenshot " + str(output / "basic.png"))
                automation.type((source / "receiver.bas").read_text() + "RUN\n")
                before_cpu = automation.command("regs")
                before_a20 = automation.command("ior 0x92 1")["values"][0] & 2
                report["post_boot_machine"] = automation.command("info")
                transport = LoggedTransport(Serial(automation), rx, tx)

                def assemble(name, monitor=False):
                    target = output / (name + (".monitor" if monitor else "") + ".bin")
                    command = ["nasm", "-f", "bin"]
                    if monitor:
                        command += ["-p", str(source / "monitor_output.inc")]
                    subprocess.run(
                        command + [str(source / name), "-o", str(target)], check=True
                    )
                    return target.read_bytes()

                probe = assemble("probe.asm")
                legacy_upload(transport, probe)
                check(
                    exact(transport, 4) == b"OK\r\n",
                    "Verification failed; see saved UART and automation logs",
                )
                report["checks"].append("legacy probe")
                bootstrap, image = build(output)
                monitor = install(transport, bootstrap, image)
                report["identity"] = monitor.identify().hex()
                report["checks"].append("bootstrap CRC and monitor identity")
                # Jump across a >1KiB padding area, then emit through the monitor.
                large = (
                    b"\xe9\x00\x08" + bytes(2048) + bytes.fromhex("b04b9a03000090cb")
                )
                monitor.upload(large)
                check(
                    monitor.call() == b"K",
                    "Verification failed; see saved UART and automation logs",
                )
                report["checks"].append("2059-byte upload/readback/seal/call")
                for name in (
                    "probe.asm",
                    "map.asm",
                    "pos.asm",
                    "fpu_probe.asm",
                    "floppy_status.asm",
                ):
                    monitor.upload(assemble(name, True))
                    data = monitor.call()
                    (output / (name + ".response")).write_bytes(data)
                    if name == "probe.asm":
                        check(
                            data == b"OK\r\n",
                            "Verification failed; see saved UART and automation logs",
                        )
                    if name == "map.asm":
                        from run_regions import validate_map

                        report["map"] = validate_map(data, backend="monitor")
                    report["checks"].append(name)
                original = monitor.read(0x20000, 256)
                monitor.test(0x20000, 256)
                check(
                    monitor.read(131072, 256) == original,
                    "Verification failed; see saved UART and automation logs",
                )
                report["checks"].append("conventional preserving test")
                report["extended"] = monitor.extended_info()
                if report["extended"]["end_exclusive"] != 0x200000:
                    raise RuntimeError(
                        "Unexpected extended-memory qualification for pinned 2MiB profile"
                    )
                if report["extended"]["end_exclusive"]:
                    original = monitor.read(0x190000, 256)
                    monitor.test(0x190000, 256)
                    check(
                        monitor.read(1638400, 256) == original,
                        "Verification failed; see saved UART and automation logs",
                    )
                    report["checks"].append("extended preserving test")
                monitor.exit()
                automation.command("step 10")
                after_cpu = automation.command("regs")
                restored = (
                    "cr0",
                    "fs",
                    "fs_base",
                    "fs_limit",
                    "gs",
                    "gs_base",
                    "gs_limit",
                    "gdtr_base",
                    "gdtr_limit",
                    "idtr_base",
                    "idtr_limit",
                )
                report["restored_cpu_state"] = {key: after_cpu[key] for key in restored}
                check(
                    all((before_cpu[key] == after_cpu[key] for key in restored)),
                    "Verification failed; see saved UART and automation logs",
                )
                check(
                    automation.command("ior 0x92 1")["values"][0] & 2 == before_a20,
                    "Verification failed; see saved UART and automation logs",
                )
                report["checks"].append("CR0/FS/GS/GDTR/IDTR/A20 restored")
                legacy_upload(transport, probe)
                check(
                    exact(transport, 4) == b"OK\r\n",
                    "Verification failed; see saved UART and automation logs",
                )
                report["checks"].append("return to BASIC and second legacy probe")
                report["final_machine"] = automation.command("info")
                check(
                    all(
                        (
                            report["final_machine"][key]
                            == report["post_boot_machine"][key]
                            for key in ("hard_resets", "soft_resets")
                        )
                    ),
                    "Verification failed; see saved UART and automation logs",
                )
                report["success"] = True
        except Exception as error:
            report["error"] = repr(error)
            raise
        finally:
            (output / "result.json").write_text(json.dumps(report, indent=2) + "\n")
            if automation:
                try:
                    automation.command("quit")
                except (OSError, ValueError):
                    pass
                automation.close()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=5)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
