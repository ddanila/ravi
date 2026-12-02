"""One-session, owner-authorized retry of diskette #4's saved boot image.

Writes only C0/H0/R1. Run only with the same diskette still inserted.
Never formats or resets the computer. Existing result prevents accidental rerun.
"""

import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "tools/ps2_basic"
sys.path.insert(0, str(SOURCE))
import send  # noqa: E402
from run_regions import receive, validate_map  # noqa: E402

OUT = Path(__file__).resolve().parent
OLD = ROOT / "reports/pc004-2026-12-01-floppy-disk4-serial-boot"
PORT = "/dev/cu.usbserial-2110"


def build(name, *defines):
    target = OUT / (name + ".bin")
    subprocess.run(
        ["nasm", "-f", "bin", *defines, str(SOURCE / name), "-o", str(target)],
        check=True,
    )
    return target.read_bytes()


def main():
    result_path = OUT / "result.json"
    if result_path.exists():
        raise RuntimeError("Existing run; refusing to repeat")
    boot = (OLD / "floppy_boot.asm.bin").read_bytes()
    assert len(boot) == 512
    assert (
        hashlib.sha256(boot).hexdigest()
        == "53446a468a0a30ddf2d0668e92c2eac9dc017914bfc908ba31a39cff44e1ec17"
    )
    stage = build("stage_boot.asm", f'-DBOOT_IMAGE="{OLD / "floppy_boot.asm.bin"}"')
    writer = build(
        "floppy_id.asm",
        "-DREAD_DATA=1",
        "-DWRITE_BOOT=1",
        "-DDMA_TRANSFER=1",
        "-DPOSITION=1",
        "-DHEAD=0",
        "-DSECTOR=1",
        "-DHEAD_LOAD=254",
        "-DSPIN=300000",
    )
    probe, mapper = build("probe.asm"), build("map.asm")
    report = {
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "verified": False,
        "attempts": [],
    }

    def save():
        result_path.write_text(json.dumps(report, indent=2) + "\n")

    try:
        save()
        for attempt in range(1, 4):
            record = {"attempt": attempt, "write_requested": False}
            report["attempts"].append(record)
            fd = os.open(PORT, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
            try:
                send.configure(fd)
                send.transfer(fd, mapper, True)
                snapshot = receive(fd, length=1296)
                (OUT / f"map-{attempt}.bin").write_bytes(snapshot)
                validate_map(snapshot)
                send.transfer(fd, stage, True)
                if receive(fd, length=512) != boot:
                    raise RuntimeError("Staging verification failed")
                record["write_requested"] = True
                save()
                send.transfer(fd, writer, True)
                raw = receive(fd, length=558, timeout=300)
                (OUT / f"write-{attempt}.bin").write_bytes(raw)
                if raw[:4] != b"FDW1":
                    raise RuntimeError("Invalid write packet")
                record.update(
                    result=raw[9:16].hex(" "),
                    data_count=int.from_bytes(raw[22:24], "little"),
                    dma_restored=raw[31:37] == raw[37:43],
                    dma_remaining=int.from_bytes(raw[43:45], "little"),
                    position_restore_failed=raw[30],
                    stage=raw[5],
                )
                send.transfer(fd, probe, True)
                if receive(fd) != b"OK\r\n":
                    raise RuntimeError("BASIC return failed")
                record["return_probe"] = "OK"
                if (
                    raw[46:] != boot
                    or not record["dma_restored"]
                    or raw[30]
                    or raw[16] != 0x80
                ):
                    raise RuntimeError("Write recovery/state verification failed")
                record["normal_completion"] = (
                    raw[5] == 0
                    and raw[8] == 7
                    and raw[9] & 0xF8 == 0
                    and raw[10:12] == b"\0\0"
                    and record["data_count"] == 512
                    and record["dma_remaining"] == 65535
                )
                save()
                print(json.dumps(record), flush=True)
            finally:
                os.close(fd)
            record["reads"] = []
            for retry in range(1, 4):
                directory = OUT / f"read-{attempt}-{retry}"
                subprocess.run(
                    [
                        sys.executable,
                        str(SOURCE / "run_floppy_id.py"),
                        "--port",
                        PORT,
                        "--read-sector",
                        "--dma-read",
                        "--position",
                        "--sector",
                        "1",
                        "--head",
                        "0",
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
                record["reads"].append(
                    {
                        "result": status["result"],
                        "success": status["sector_read_success"],
                    }
                )
                if (
                    status["position"]["restore_failed"]
                    or not status["dma"]["registers_restored"]
                ):
                    raise RuntimeError("Read recovery failed")
                if (
                    status["sector_read_success"]
                    and (directory / "sector-candidate.bin").read_bytes() == boot
                ):
                    report["verified"] = True
                    break
                save()
            if report["verified"]:
                break
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        report["finished_utc"] = datetime.now(timezone.utc).isoformat()
        save()
        print(json.dumps(report, indent=2), flush=True)


if __name__ == "__main__":
    main()
