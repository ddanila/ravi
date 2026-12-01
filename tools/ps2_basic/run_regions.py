"""Qualify PC004's current map, then test only 0x20000..0x9bfff and return."""

import argparse
import hashlib
import json
import os
import select
import struct
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import send


def validate_map(data, backend="basic", *, scratch_regions=((0x20000, 0xA0000),)):
    """Check layout and reject interrupt targets in memory this operation uses.

    The default retains the RAM-test guard. Register-only diagnostics may pass
    an empty tuple when their payload uses no upper-conventional scratch.
    """
    if len(data) != 1296 or data[:4] != b"MAP1":
        raise ValueError("Incomplete or invalid memory snapshot")
    registers = dict(
        zip(
            ["cs", "ds", "es", "ss", "sp", "entry_offset"],
            struct.unpack_from("<6H", data, 4),
        )
    )
    if any(
        registers[name] != (0x7000 if backend == "monitor" else 0x60)
        for name in ("cs", "ds", "es", "ss")
    ):
        raise ValueError("BASIC segments differ from qualified PC004 layout")
    if not (
        0 <= registers["entry_offset"] <= 0xF000
        if backend == "monitor"
        else 0x400 <= registers["entry_offset"] <= 0xF000
    ):
        raise ValueError("Unexpected payload offset")
    bda = data[16:272]
    conventional = struct.unpack_from("<H", bda, 0x13)[0]
    ebda = struct.unpack_from("<H", bda, 0x0E)[0]
    if conventional != 639 or ebda != 0x9FC0:
        raise ValueError("BIOS memory limits differ from qualified PC004 layout")
    for number in range(256):
        offset, segment = struct.unpack_from("<HH", data, 272 + 4 * number)
        physical = segment * 16 + offset
        if any(start <= physical < end for start, end in scratch_regions):
            raise ValueError(
                f"Interrupt vector {number:02x} points into upper conventional RAM"
            )
    return {
        "registers": registers,
        "conventional_kib": conventional,
        "ebda_segment": ebda,
    }


def receive(fd, length=None, timeout=10):
    deadline = time.monotonic() + timeout
    cached = send.monitor_receive(fd, length)
    if cached is not None:
        return cached
    result = bytearray()
    while time.monotonic() < deadline:
        if select.select([fd], [], [], max(0, deadline - time.monotonic()))[0]:
            byte = os.read(fd, 1)
            if not byte:
                raise ConnectionError("Serial connection closed")
            result.extend(byte)
            if length is not None and len(result) == length:
                return bytes(result)
            if length is None and byte == b"\n":
                return bytes(result)
            if len(result) > (length if length is not None else 2048):
                raise ValueError("Unexpected diagnostic response")
    raise TimeoutError(
        f"Diagnostic response incomplete: {bytes(result)!r}; no automatic retry"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    parser.add_argument("--backend", choices=("basic", "monitor"), default="basic")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    source = Path(__file__).parent
    report = {
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "port": args.port,
        "backend": args.backend,
        "regions": [],
        "success": False,
    }
    report["backend"] = args.backend

    def save_report():
        (args.output / "result.json").write_text(json.dumps(report, indent=2) + "\n")

    with tempfile.TemporaryDirectory() as directory:
        binary = Path(directory) / "payload.bin"

        def build(name, *defines):
            subprocess.run(
                send.assembler(args.backend)
                + [*defines, str(source / name), "-o", str(binary)],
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
            save_report()
            print(
                f"Map verified for {args.backend}; reserved regions will be excluded.",
                flush=True,
            )
            for start in range(0x2000, 0x9C00, 0x800):
                end = min(start + 0x800, 0x9C00)
                if args.backend == "monitor" and (
                    start < 0x8000 and end > 0x7000 or end > 0x9000
                ):
                    continue
                payload = build(
                    "region.asm", f"-DSTART_SEG={start}", f"-DEND_SEG={end}"
                )
                record = {
                    "start": start * 16,
                    "end_exclusive": end * 16,
                    "sha256": hashlib.sha256(payload).hexdigest(),
                }
                report["regions"].append(record)
                save_report()
                send.transfer(fd, payload, execute=True)
                response = receive(fd)
                record["response"] = response.decode("ascii", errors="backslashreplace")
                save_report()
                print(f"{start * 16:05X}-{end * 16 - 1:05X}: {response!r}", flush=True)
                if response != b"REGION PASS\r\n":
                    raise ValueError(
                        "Region did not pass; remaining regions will not be tested"
                    )
            send.transfer(fd, build("probe.asm"), execute=True)
            response = receive(fd)
            report["return_probe"] = response.decode("ascii", errors="backslashreplace")
            if response != b"OK\r\n":
                raise ValueError("Final return probe did not respond OK")
            report["success"] = True
            report["tested_bytes"] = sum(
                r["end_exclusive"] - r["start"] for r in report["regions"]
            )
            print(f"{report['tested_bytes']} bytes passed; final probe OK.", flush=True)
        except Exception as error:
            report["error"] = str(error)
            raise
        finally:
            try:
                send.finish(fd, report, args.output)
            finally:
                os.close(fd)
            report["finished_utc"] = datetime.now(timezone.utc).isoformat()
            save_report()


if __name__ == "__main__":
    main()
