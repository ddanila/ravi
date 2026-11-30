"""Capture PC004 ESDI pending completion and optionally query device configuration."""

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import send
from run_regions import receive, validate_map


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--query",
        action="store_true",
        help="Query configuration of devices 0 and 1 after acknowledging pending status",
    )
    parser.add_argument(
        "--device-status",
        action="store_true",
        help="Query device status instead of configuration (implies --query)",
    )
    args = parser.parse_args()
    if args.device_status:
        args.query = True
    args.output.mkdir(parents=True, exist_ok=False)
    report = {"started_utc": datetime.now(timezone.utc).isoformat(), "success": False}
    source = Path(__file__).parent
    with tempfile.TemporaryDirectory() as directory:
        binary = Path(directory) / "payload.bin"

        def build(name):
            subprocess.run(
                [
                    "nasm",
                    "-f",
                    "bin",
                    *(
                        ["-DQUERY=1", f"-DINFO_CMD={8 if args.device_status else 9}"]
                        if name == "esdi_info.asm" and args.query
                        else []
                    ),
                    str(source / name),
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
            report["map"] = validate_map(snapshot)
            report["bios_disk_count"] = snapshot[16 + 0x75]
            payload = build("esdi_info.asm")
            report["payload_sha256"] = hashlib.sha256(payload).hexdigest()
            send.transfer(fd, payload, execute=True)
            data = receive(fd, length=194)
            (args.output / "info.bin").write_bytes(data)
            if data[:4] != b"ESI1":
                raise ValueError("Invalid POS response")
            report.update(port94=data[4], port96=data[5], status=data[6])
            report["slots"] = [
                {
                    "slot": slot + 1,
                    "id": f"{int.from_bytes(data[7 + slot * 8 : 9 + slot * 8], 'little'):04X}",
                    "pos": data[7 + slot * 8 : 15 + slot * 8].hex(" "),
                }
                for slot in range(8)
            ]
            report["records"] = []
            for offset in (71, 111, 151):
                record = data[offset : offset + 40]
                report["records"].append(
                    {
                        "stage": record[0],
                        "initial_bsr": record[1],
                        "isr": record[2],
                        "pre_eoi_bsr": record[3],
                        "word_count": record[4],
                        "words": [
                            f"{int.from_bytes(record[i : i + 2], 'little'):04X}"
                            for i in range(
                                6, 6 + (record[4] if 1 <= record[4] <= 16 else 0) * 2, 2
                            )
                        ],
                        "eoi": record[38],
                    }
                )
            report["restoration"] = list(data[191:])
            print(json.dumps(report, indent=2), flush=True)
            send.transfer(fd, build("probe.asm"), execute=True)
            response = receive(fd)
            report["return_probe"] = response.decode("ascii", errors="backslashreplace")
            if response != b"OK\r\n":
                raise ValueError("Return probe failed")
            report["success"] = (
                data[6] == 0
                and data[191:] == bytes([0x14, 0x27, 0])
                and data[71] in (0, 1)
                and (not args.query or data[111] == data[151] == 0)
            )
            print(f"Return probe: {response!r}", flush=True)
        except Exception as error:
            report["error"] = str(error)
            raise
        finally:
            os.close(fd)
            report["finished_utc"] = datetime.now(timezone.utc).isoformat()
            (args.output / "result.json").write_text(
                json.dumps(report, indent=2) + "\n"
            )


if __name__ == "__main__":
    main()
