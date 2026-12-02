"""Install the PC004 serial boot sector, with exact preimage guard and readback.

Writes only C0/H0/R1. Never formats, retries a write, or resets the computer.
The original boot sector is saved before staging or writing. A reboot is manual.
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import send
from run_regions import receive

SOURCE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    parser.add_argument("--expected-boot", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--write-boot-sector", action="store_true", required=True)
    args = parser.parse_args()
    expected = args.expected_boot.read_bytes()
    if len(expected) != 512 or expected[510:] != b"\x55\xaa":
        parser.error("Expected boot must be a saved 512-byte boot sector")
    if (
        expected[11:13] != b"\0\2"
        or expected[19:21] != b"\x40\x0b"
        or expected[24:28] != b"\x12\0\2\0"
    ):
        parser.error("Only the qualified 1.44 MB geometry is supported")
    args.output.mkdir(parents=True, exist_ok=False)
    out = args.output.resolve()
    report = {
        "success": False,
        "write_requested": False,
        "started_utc": datetime.now(timezone.utc).isoformat(),
    }

    def read_boot(name):
        for attempt in range(1, 4):
            directory = out / (name if attempt == 1 else f"{name}-attempt{attempt}")
            subprocess.run(
                [
                    sys.executable,
                    str(SOURCE / "run_floppy_id.py"),
                    "--port",
                    args.port,
                    "--read-sector",
                    "--dma-read",
                    "--sector",
                    "1",
                    "--head",
                    "0",
                    "--position",
                    "--head-load-ms",
                    "254",
                    "--spin-polls",
                    "300000",
                    "--output",
                    str(directory),
                ],
                check=True,
            )
            status = json.loads((directory / "result.json").read_text())
            if status["position"]["restore_failed"]:
                raise RuntimeError("Position restoration failed; no retry")
            if status["sector_read_success"]:
                report[name + "_successful_attempt"] = attempt
                return (directory / "sector-candidate.bin").read_bytes()
        raise RuntimeError("Boot-sector read failed three times")

    def build(name, *defines):
        target = out / (name + ".bin")
        subprocess.run(
            ["nasm", "-f", "bin", *defines, str(SOURCE / name), "-o", str(target)],
            check=True,
        )
        return target.read_bytes()

    try:
        original = read_boot("before")
        if original != expected:
            raise RuntimeError(
                "Current boot sector differs from expected disk; no write"
            )
        original_path = out / "original-boot.bin"
        original_path.write_bytes(original)
        boot = build("floppy_boot.asm", f'-DORIGINAL_BOOT="{original_path}"')
        if (
            len(boot) != 512
            or boot[11:62] != original[11:62]
            or boot[8:11] != b"\x20\x33\x79"
        ):
            raise RuntimeError("Built boot sector failed structural checks")
        report["original_sha256"] = hashlib.sha256(original).hexdigest()
        report["installed_sha256"] = hashlib.sha256(boot).hexdigest()
        stage = build("stage_boot.asm", f'-DBOOT_IMAGE="{out / "floppy_boot.asm.bin"}"')
        writer = build(
            "floppy_id.asm",
            "-DREAD_DATA=1",
            "-DWRITE_BOOT=1",
            "-DDMA_TRANSFER=1",
            "-DPOSITION=1",
            "-DHEAD=0",
            "-DCYLINDER=0",
            "-DSECTOR=1",
            "-DHEAD_LOAD=254",
            "-DSPIN=300000",
        )
        probe = build("probe.asm")
        fd = os.open(args.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            send.configure(fd)
            send.transfer(fd, stage, execute=True)
            if receive(fd, length=512) != boot:
                raise RuntimeError("Staged RAM differs; disk write withheld")
            report["staged_ram_verified"] = True
            report["write_requested"] = True
            (out / "result.json").write_text(json.dumps(report, indent=2) + "\n")
            send.transfer(fd, writer, execute=True)
            raw = receive(fd, length=558, timeout=300)
            (out / "write-status.bin").write_bytes(raw)
            report["write_result"] = raw[9:16].hex(" ")
            report["write_data_count"] = int.from_bytes(raw[22:24], "little")
            report["dma_registers_restored"] = raw[31:37] == raw[37:43]
            report["dma_remaining_count"] = int.from_bytes(raw[43:45], "little")
            report["write_controller_success"] = (
                raw[:4] == b"FDW1"
                and raw[5] == 0
                and raw[8] == 7
                and raw[9] & 0xF8 == 0
                and raw[10] == 0
                and raw[11] == 0
                and raw[16] == 0x80
                and raw[30] == 0
                and report["write_data_count"] == 512
                and report["dma_registers_restored"]
                and report["dma_remaining_count"] == 65535
                and raw[45] == 1
                and raw[46:] == boot
            )
            send.transfer(fd, probe, execute=True)
            if receive(fd) != b"OK\r\n":
                raise RuntimeError("BASIC return probe failed; no further commands")
            report["return_probe"] = "OK"
            if not report["dma_registers_restored"] or raw[30]:
                raise RuntimeError(
                    "DMA/position restoration failed; no further commands"
                )
        finally:
            os.close(fd)
        # A complete, framed controller error is still followed by readback, not a retry.
        actual = read_boot("after")
        report["readback_verified"] = actual == boot
        if not report["write_controller_success"] or actual != boot:
            raise RuntimeError(
                "Write/readback failed; original saved, no automatic rewrite"
            )
        report["success"] = True
        report["boot_tested_on_hardware"] = False
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        report["finished_utc"] = datetime.now(timezone.utc).isoformat()
        (out / "result.json").write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
