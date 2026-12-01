"""Read-only floppy register snapshot with map guard and fresh BASIC return probe."""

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
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    report = {"started_utc": datetime.now(timezone.utc).isoformat(), "success": False}
    report["backend"] = args.backend
    source = Path(__file__).parent
    with tempfile.TemporaryDirectory() as directory:
        binary = Path(directory) / "payload.bin"

        def build(name):
            subprocess.run(
                send.assembler(args.backend) + [str(source / name), "-o", str(binary)],
                check=True,
            )
            return binary.read_bytes()

        fd = os.open(args.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            send.configure(fd, args.backend)
            send.transfer(fd, build("map.asm"), execute=True)
            snapshot = receive(fd, length=1296)
            (args.output / "map.bin").write_bytes(snapshot)
            report["map"] = validate_map(snapshot, backend=args.backend)
            bda = snapshot[16:272]
            report["bda"] = {
                "equipment_word": f"{int.from_bytes(bda[0x10:0x12], 'little'):04X}",
                "floppy_state_3e_42": bda[0x3E:0x43].hex(" "),
                "floppy_state_8b_95": bda[0x8B:0x96].hex(" "),
            }
            payload = build("floppy_status.asm")
            report["payload_sha256"] = hashlib.sha256(payload).hexdigest()
            send.transfer(fd, payload, execute=True)
            data = receive(fd, length=84)
            (args.output / "status.bin").write_bytes(data)
            if data[:4] != b"FDS1":
                raise ValueError("Invalid floppy snapshot")
            report["samples"] = [
                dict(
                    zip(
                        ("sra", "srb", "dor", "msr", "rate_change"),
                        (f"{value:02X}" for value in data[i : i + 5]),
                    )
                )
                for i in range(4, 84, 5)
            ]
            send.transfer(fd, build("probe.asm"), execute=True)
            response = receive(fd)
            report["return_probe"] = response.decode("ascii", errors="backslashreplace")
            if response != b"OK\r\n":
                raise ValueError("Return probe failed")
            report["success"] = True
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
            print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
