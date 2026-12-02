"""Capture extended CMOS or run one read-only IBM ESDI BIOS call under RAVI.

No configuration restore is implemented. Disk calls use IBM BIOS timeouts;
host timeout never triggers another upload or controller reset.
"""

import argparse
import hashlib
import json
import os
import struct
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import send
from run_regions import receive, validate_map

OPERATIONS = {
    "parameters": 0x0800,
    "pos": 0x1C0C,
    "adapter": 0x1C0B,
    "device": 0x1C0A,
    "read-first": 0x0201,
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("operation", choices=["nvram", "cmos", *OPERATIONS])
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    report = {
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "operation": args.operation,
        "success": False,
    }

    def save():
        (args.output / "result.json").write_text(json.dumps(report, indent=2) + "\n")

    with tempfile.TemporaryDirectory() as work:

        def build(name, *defines):
            binary = Path(work) / "payload.bin"
            subprocess.run(
                [
                    "nasm",
                    "-f",
                    "bin",
                    *defines,
                    str(Path(__file__).with_name(name)),
                    "-o",
                    str(binary),
                ],
                check=True,
            )
            return binary.read_bytes()

        fd = os.open(args.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            send.configure(fd)
            send.transfer(fd, build("map.asm"), execute=True)
            snapshot = receive(fd, length=1296)
            (args.output / "map.bin").write_bytes(snapshot)
            report["map"] = validate_map(
                snapshot,
                scratch_regions=()
                if args.operation in ("nvram", "cmos")
                else ((0x20000, 0x20200),),
            )
            if report["map"]["registers"]["entry_offset"] != 0x949:
                raise ValueError("Requires RAVI entry at 0060:0949")
            if args.operation == "nvram":
                payload = build("nvram_read.asm")
            elif args.operation == "cmos":
                payload = build("cmos_read.asm")
            else:
                payload = build(
                    "esdi_bios_read.asm", f"-DOPERATION={OPERATIONS[args.operation]}"
                )
            report["payload_sha256"] = hashlib.sha256(payload).hexdigest()
            (args.output / "payload.bin").write_bytes(payload)
            save()
            send.transfer(fd, payload, execute=True)
            marker = receive(fd, length=4)
            report["marker"] = marker.hex()
            save()
            if args.operation == "nvram":
                if marker != b"NVR1":
                    raise ValueError(f"Unexpected NVRAM marker: {marker!r}")
                data = receive(fd, length=2048)
                (args.output / "extended-cmos.bin").write_bytes(data)
                report["sha256"] = hashlib.sha256(data).hexdigest()
            elif args.operation == "cmos":
                if marker != b"C641":
                    raise ValueError(f"Unexpected CMOS marker: {marker!r}")
                data = marker + receive(fd, length=84)
                (args.output / "response.bin").write_bytes(data)
                report.update(port61=data[4], port92=data[5], status=data[6])
                report["bios_identity"] = data[8:24].hex()
                report["password_area_locked"] = bool(data[5] & 8)
                if data[6]:
                    report["refused"] = "Parity/channel-check latch is pending"
                else:
                    (args.output / "cmos.bin").write_bytes(data[24:])
                    report["sha256"] = hashlib.sha256(data[24:]).hexdigest()
            elif marker == b"NO13":
                report["refused"] = "Installed IBM BIOS identity/vector guard failed"
            else:
                if marker != b"BG" + struct.pack("<H", OPERATIONS[args.operation]):
                    raise ValueError(f"Unexpected BIOS start marker: {marker!r}")
                print(
                    "IBM BIOS call started; waiting for its own timeout policy.",
                    flush=True,
                )
                data = receive(fd, length=534, timeout=240)
                (args.output / "response.bin").write_bytes(data)
                if data[:4] != b"BI01":
                    raise ValueError("Unexpected BIOS result header")
                values = struct.unpack_from("<8H", data, 6)
                report["registers"] = dict(
                    zip(
                        ("operation", "flags", "ax", "bx", "cx", "dx", "es", "di"),
                        (f"{v:04X}" for v in values),
                    )
                )
                report["bios_carry"] = bool(values[1] & 1)
                report["bios_ah"] = values[2] >> 8
                report["bios_success"] = (
                    not report["bios_carry"] and not report["bios_ah"]
                )
                report["buffer_first_32"] = data[22:54].hex(" ")
                if args.operation == "read-first" and report["bios_success"]:
                    (args.output / "sector-0.bin").write_bytes(data[22:])
                    report["sector_sha256"] = hashlib.sha256(data[22:]).hexdigest()
                print(json.dumps(report, indent=2), flush=True)
            save()
            send.transfer(fd, build("probe.asm"), execute=True)
            response = receive(fd)
            report["return_probe"] = response.decode("ascii", errors="backslashreplace")
            if response != b"OK\r\n":
                raise ValueError("Return probe failed")
            report["success"] = "refused" not in report
            print(f"Return probe: {response!r}", flush=True)
        except Exception as error:
            report["error"] = str(error)
            raise
        finally:
            os.close(fd)
            report["finished_utc"] = datetime.now(timezone.utc).isoformat()
            save()


if __name__ == "__main__":
    main()
