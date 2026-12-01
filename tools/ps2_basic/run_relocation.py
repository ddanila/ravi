"""Run PC004's verified relocation rehearsal, optionally followed by low-RAM patterns."""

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
    parser.add_argument("--test-after-dry", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    source = Path(__file__).parent
    report = {
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "port": args.port,
        "test_after_dry": args.test_after_dry,
        "stages": [],
        "success": False,
    }
    report["backend"] = args.backend

    def save():
        (args.output / "result.json").write_text(json.dumps(report, indent=2) + "\n")

    with tempfile.TemporaryDirectory() as directory:
        binary = Path(directory) / "payload.bin"

        def build(name, *defines):
            subprocess.run(
                ["nasm", "-f", "bin", *defines, str(source / name), "-o", str(binary)],
                check=True,
            )
            return binary.read_bytes()

        fd = os.open(args.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            send.configure(fd, args.backend)
            if args.backend == "monitor":
                send.finish(
                    fd, report, args.output
                )  # low-memory relocation retains its qualified BASIC ABI

            def snapshot(name):
                send.transfer(fd, build("map.asm"), execute=True)
                data = receive(fd, length=1296)
                (args.output / f"{name}.bin").write_bytes(data)
                result = validate_map(data)
                report[name] = result
                save()
                return result

            def execute(name, payload, expected):
                stage = {"name": name, "sha256": hashlib.sha256(payload).hexdigest()}
                report["stages"].append(stage)
                save()
                send.transfer(fd, payload, execute=True)
                response = receive(fd, timeout=45)
                stage["response"] = response.decode("ascii", errors="backslashreplace")
                save()
                print(f"{name}: {response!r}", flush=True)
                if response != expected:
                    raise ValueError(
                        f"Unexpected {name} result; no more uploads or automatic retries. "
                        "If the response requests R/S, the upper recovery loop is active."
                    )

            initial_map = snapshot("map_before")
            execute(
                "dry_round_trip", build("relocate.asm", "-DDRY=1"), b"LOW DRY PASS\r\n"
            )
            execute("probe_after_dry", build("probe.asm"), b"OK\r\n")
            if snapshot("map_after_dry") != initial_map:
                raise ValueError("Memory layout changed after rehearsal; test withheld")
            if args.test_after_dry:
                execute(
                    "low_patterns",
                    build("relocate.asm", "-DDRY=0"),
                    b"LOW TEST PASS\r\n",
                )
                execute("probe_after_test", build("probe.asm"), b"OK\r\n")
                if snapshot("map_after_test") != initial_map:
                    raise ValueError("Memory layout changed after low-memory test")
                report["tested_start"] = 0x500
                report["tested_end_exclusive"] = 0x20000
                report["tested_bytes"] = 0x20000 - 0x500
                report["pattern_passes_per_256_byte_block"] = 14
            report["success"] = True
            print(
                "Return and memory layout verified; BASIC receiver ready.", flush=True
            )
        except Exception as error:
            report["error"] = str(error)
            raise
        finally:
            try:
                if args.backend == "monitor" and report["success"]:
                    send.configure(fd, "monitor")
                    send.finish(fd, report, args.output)
            except Exception as error:
                report["success"] = False
                report["monitor_return_error"] = str(error)
                raise
            finally:
                os.close(fd)
                report["finished_utc"] = datetime.now(timezone.utc).isoformat()
                save()


if __name__ == "__main__":
    main()
