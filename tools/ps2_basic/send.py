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

# Optional resident-monitor backend. Legacy functions above remain the default.
_basic_configure = configure
_basic_transfer = transfer
_monitor_sessions = {}
_monitor_pending = {}


def assembler(backend="basic"):
    command = ["nasm", "-f", "bin"]
    if backend == "monitor":
        command += ["-p", str(Path(__file__).with_name("monitor_output.inc"))]
    return command


def configure(fd, backend="basic"):
    _basic_configure(fd)
    if backend == "basic":
        return
    if backend != "monitor":
        raise ValueError("Unknown execution backend")
    import tempfile

    from ravi.backends.ps2.bootstrap import install
    from ravi.backends.ps2.build import build
    from ravi.transport import FDTransport

    with tempfile.TemporaryDirectory() as work:
        bootstrap, image = build(work)
        transport = FDTransport(fd)
        try:
            _monitor_sessions[fd] = install(transport, bootstrap, image)
        except Exception:
            transport.close()
            raise
        _monitor_pending[fd] = bytearray()


def transfer(fd, payload, execute=False):
    monitor = _monitor_sessions.get(fd)
    if monitor is None:
        return _basic_transfer(fd, payload, execute)
    if _monitor_pending[fd]:
        raise ValueError("Previous diagnostic response has not been consumed")
    monitor.upload(payload)
    if execute:
        _monitor_pending[fd].extend(monitor.call())
    return payload


def monitor_receive(fd, length=None):
    if fd not in _monitor_sessions:
        return None
    pending = _monitor_pending[fd]
    if length is None:
        try:
            count = pending.index(10) + 1
        except ValueError as error:
            raise ValueError("Diagnostic returned without a complete line") from error
    else:
        count = length
    if len(pending) < count:
        raise ValueError("Diagnostic returned a short response")
    result = bytes(pending[:count])
    del pending[:count]
    return result


def _finish(fd):
    monitor = _monitor_sessions.pop(fd, None)
    _monitor_pending.pop(fd, None)
    if monitor is not None:
        try:
            if monitor.uncertain or monitor.recovery_required:
                raise RuntimeError(
                    f"Monitor left resident; last request {monitor.request_id}. "
                    "Reconnect explicitly with --attach --last-request; no reset or replay."
                )
            if not monitor.uncertain and not monitor.recovery_required:
                monitor.exit()
                # The qualified position-independent legacy OK probe, rebuilt
                # from source to prove BASIC accepted another complete upload.
                import subprocess
                import tempfile

                from ravi.backends.ps2.bootstrap import exact, legacy_upload

                with tempfile.TemporaryDirectory() as work:
                    binary = Path(work) / "probe.bin"
                    subprocess.run(
                        assembler()
                        + [
                            str(Path(__file__).with_name("probe.asm")),
                            "-o",
                            str(binary),
                        ],
                        check=True,
                    )
                    legacy_upload(monitor.transport, binary.read_bytes())
                    if exact(monitor.transport, 4) != b"OK\r\n":
                        raise ValueError(
                            "Return to BASIC could not be verified; no retry"
                        )
        finally:
            monitor.transport.close()


def finish(fd, report=None, output=None):
    """Record return failures even when a runner is already in its finally block."""
    try:
        _finish(fd)
    except BaseException as error:
        if report is not None:
            report["success"] = False
            report["monitor_return_error"] = str(error)
            if output is not None:
                import json
                from datetime import datetime, timezone

                report["finished_utc"] = datetime.now(timezone.utc).isoformat()
                (Path(output) / "result.json").write_text(
                    json.dumps(report, indent=2) + "\n"
                )
        raise
