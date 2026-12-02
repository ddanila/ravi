"""Read PC004 MCA POS registers, then verify return to the BASIC receiver."""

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
    parser.add_argument("--backend", choices=("basic", "monitor"), default="basic")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--esdi-status",
        action="store_true",
        help="Temporarily enable qualified ESDI I/O to sample Basic Status",
    )
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    report = {"started_utc": datetime.now(timezone.utc).isoformat(), "success": False}
    report["backend"] = args.backend
    source = Path(__file__).parent
    with tempfile.TemporaryDirectory() as directory:
        binary = Path(directory) / "payload.bin"

        def build(name):
            subprocess.run(
                send.assembler(args.backend)
                + [
                    *(
                        ["-DESDI_STATUS=1"]
                        if name == "pos.asm" and args.esdi_status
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
            send.configure(fd, args.backend)
            send.transfer(fd, build("map.asm"), execute=True)
            snapshot = receive(fd, length=1296)
            (args.output / "map.bin").write_bytes(snapshot)
            report["map"] = validate_map(
                snapshot, backend=args.backend, scratch_regions=()
            )
            report["bios_disk_count"] = snapshot[16 + 0x75]
            payload = build("pos.asm")
            report["payload_sha256"] = hashlib.sha256(payload).hexdigest()
            send.transfer(fd, payload, execute=True)
            data = receive(fd, length=90 if args.esdi_status else 71)
            (args.output / "pos.bin").write_bytes(data)
            if data[:4] != b"POS1":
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
            if args.esdi_status:
                report["esdi_status"] = {
                    "samples": data[71:87].hex(" "),
                    "restored_pos2": data[87],
                    "restored_pos3": data[88],
                    "status": data[89],
                }
            print(json.dumps(report, indent=2), flush=True)
            send.transfer(fd, build("probe.asm"), execute=True)
            response = receive(fd)
            report["return_probe"] = response.decode("ascii", errors="backslashreplace")
            if response != b"OK\r\n":
                raise ValueError("Return probe failed")
            report["success"] = data[6] == 0 and (
                not args.esdi_status or data[87:] == bytes([0x14, 0x27, 0])
            )
            print(f"Return probe: {response!r}", flush=True)
        except Exception as error:
            report["error"] = str(error)
            raise
        finally:
            try:
                send.finish(fd, report, args.output)
            finally:
                os.close(fd)
            report["finished_utc"] = datetime.now(timezone.utc).isoformat()
            (args.output / "result.json").write_text(
                json.dumps(report, indent=2) + "\n"
            )


if __name__ == "__main__":
    main()
