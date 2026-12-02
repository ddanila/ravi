"""Temporary faster-baud test; payload always returns to 9600."""

import argparse
import json
import os
import select
import subprocess
import tempfile
import termios
import time
from pathlib import Path

import send


def exact(fd, count, timeout):
    result = bytearray()
    deadline = time.monotonic() + timeout
    while len(result) < count:
        left = deadline - time.monotonic()
        if left <= 0 or not select.select([fd], [], [], left)[0]:
            raise TimeoutError(f"Received {len(result)}/{count} bytes")
        result.extend(os.read(fd, count - len(result)))
    return bytes(result)


def speed(fd, value):
    attrs = termios.tcgetattr(fd)
    attrs[4] = attrs[5] = value
    termios.tcsetattr(fd, termios.TCSANOW, attrs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--timeout-test", action="store_true")
    parser.add_argument(
        "--baud", type=int, choices=(38400, 57600, 115200), default=38400
    )
    args = parser.parse_args()
    root = Path(__file__).parent
    with tempfile.TemporaryDirectory() as work:
        binaries = {}
        for name in ("probe", "baud_test"):
            binary = Path(work) / f"{name}.bin"
            subprocess.run(
                [
                    "nasm",
                    "-f",
                    "bin",
                    f"-DDIVISOR={115200 // args.baud}",
                    str(root / f"{name}.asm"),
                    "-o",
                    str(binary),
                ],
                check=True,
            )
            binaries[name] = binary.read_bytes()
        fd = os.open(args.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        report = {"baud": args.baud, "bytes": 4096, "chunk_bytes": 64}
        report["timeout_test"] = args.timeout_test
        try:
            send.configure(fd)
            send.transfer(fd, binaries["probe"], execute=True)
            if exact(fd, 4, 3) != b"OK\r\n":
                raise RuntimeError("Initial 9600 probe failed")
            send.transfer(fd, binaries["baud_test"], execute=True)
            started = time.monotonic()
            try:
                speed(fd, getattr(termios, f"B{args.baud}"))
                data = bytes((i * 73 + i // 256) & 255 for i in range(4096))
                if args.timeout_test:
                    data = b""
                for offset in range(0, len(data), 64):
                    chunk = data[offset : offset + 64]
                    if os.write(fd, chunk) != len(chunk):
                        raise OSError("Short serial write")
                    if exact(fd, len(chunk), 2) != chunk:
                        raise ValueError(f"Echo mismatch at chunk offset {offset}")
                report["echo_verified"] = not args.timeout_test
                report["seconds"] = time.monotonic() - started
            except Exception as error:
                report["error"] = str(error)
            finally:
                speed(fd, termios.B9600)
            # The target's global timeout is ten seconds; no retry at high speed.
            status = exact(fd, 4, 15)
            report["status_hex"] = status.hex()
            if status[:2] != b"BT":
                raise RuntimeError("Missing restoration marker; do not upload again")
            send.transfer(fd, binaries["probe"], execute=True)
            report["return_probe"] = exact(fd, 4, 3).decode("ascii")
            report["success"] = (
                (args.timeout_test or report.get("echo_verified", False))
                and status == (b"BT\0\1" if args.timeout_test else b"BT\0\0")
                and report["return_probe"] == "OK\r\n"
            )
        finally:
            os.close(fd)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(report, indent=2) + "\n")
            print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
