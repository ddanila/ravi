"""Send one fixed-size, echoed RAM block to the PC004 ROM BASIC receiver."""

import argparse
import os
import select
import termios
import time
from pathlib import Path


def read_byte(fd, timeout=2.0):
    if not select.select([fd], [], [], timeout)[0]:
        raise TimeoutError(
            "No echo; stop BASIC with Ctrl+Break, then RUN before retrying"
        )
    data = os.read(fd, 1)
    if not data:
        raise ConnectionError("Serial port closed")
    return data


def configure(fd):
    attrs = termios.tcgetattr(fd)
    attrs[0] = attrs[1] = attrs[3] = 0
    attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    attrs[4] = attrs[5] = termios.B9600
    attrs[6][termios.VMIN] = 0
    attrs[6][termios.VTIME] = 0
    termios.tcsetattr(fd, termios.TCSANOW, attrs)
    termios.tcflush(fd, termios.TCIFLUSH)


def transfer(fd, payload, execute=False):
    if not 1 <= len(payload) <= 1024:
        raise ValueError("Payload must contain 1..1024 bytes")
    block = payload.ljust(1024, b"\0")
    for offset, value in enumerate(block):
        sent = bytes([value])
        if os.write(fd, sent) != 1:
            raise OSError("Incomplete serial write")
        echoed = read_byte(fd)
        if echoed != sent:
            raise ValueError(
                f"RAM echo mismatch at {offset}: {echoed.hex()} != {sent.hex()}; "
                "execution withheld. Ctrl+Break then RUN before retrying."
            )
    # Allow BASIC to leave its receive loop before sending the commit/abort byte.
    time.sleep(0.05)
    if os.write(fd, b"G" if execute else b"R") != 1:
        raise OSError("Incomplete command write")
    # One command byte takes ~1 ms at 9600 baud. Avoid an unbounded tcdrain.
    time.sleep(0.02)
    return block


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("payload", type=Path)
    args = parser.parse_args()
    payload = args.payload.read_bytes()
    if not 1 <= len(payload) <= 1024:
        parser.error("Payload must contain 1..1024 bytes")
    fd = os.open(args.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        configure(fd)
        transfer(fd, payload, args.execute)
        print("1024 RAM bytes echoed and verified.")
        if args.execute:
            print("Sent G once; execution requested (no automatic retry).")
            deadline = time.monotonic() + 2
            response = bytearray()
            while time.monotonic() < deadline:
                if select.select([fd], [], [], max(0, deadline - time.monotonic()))[0]:
                    chunk = os.read(fd, 4096)
                    if not chunk:
                        break
                    response.extend(chunk)
            print(f"Response: {bytes(response)!r}")
        else:
            print("Execution skipped; receiver reset for the next block.")
    finally:
        os.close(fd)


if __name__ == "__main__":
    main()
