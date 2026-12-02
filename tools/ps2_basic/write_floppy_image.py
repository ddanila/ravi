"""Write and independently read back a 1.44 MB image, floppy drive 0 only.

Uses bounded direct-FDC payloads; never calls an HDD BIOS or controller.
The temporary 115200 RAM session always returns to the 9600 boot receiver.
"""

import argparse
import hashlib
import json
import os
import signal
import subprocess
import tempfile
import termios
import time
from pathlib import Path

import send
from run_baud_test import exact, speed
from run_regions import validate_map

SOURCE = Path(__file__).parent
TRACK_BYTES = 18 * 512


def build(name, destination, max_bytes=1024, **defines):
    subprocess.run(
        [
            "nasm",
            "-f",
            "bin",
            *[f"-D{k}={v}" for k, v in defines.items()],
            str(SOURCE / name),
            "-o",
            str(destination),
        ],
        check=True,
    )
    payload = destination.read_bytes()
    if len(payload) > max_bytes:
        raise ValueError("Payload exceeds receiver block")
    return payload


def decode(raw, kind):
    expected_size = 72 if kind == "format" else TRACK_BYTES
    magic = {"read": b"FDR1", "write": b"FDW2", "format": b"FDF2"}[kind]
    if len(raw) != 46 + expected_size or raw[:4] != magic:
        raise ValueError("Invalid controller response framing")
    restored = raw[31:37] == raw[37:43] and raw[30] == 0
    result = {
        "stage": raw[5],
        "fdc_result": raw[9:16].hex(),
        "restored": restored,
        "data_count": int.from_bytes(raw[22:24], "little"),
        "dma_remaining": int.from_bytes(raw[43:45], "little"),
    }
    if not restored or raw[16] != 0x80 or raw[17] & 3:
        raise RuntimeError(f"Controller cleanup failed: {result}")
    result["success"] = (
        raw[5] == 0
        and raw[8] == 7
        and raw[9] & 0xF8 == 0
        and raw[10:12] == b"\0\0"
        and result["data_count"] == expected_size
        and result["dma_remaining"] == 65535
        and raw[45] == 1
    )
    return result


class FastSession:
    def __init__(self, fd, code_bytes=1024, data_bytes=TRACK_BYTES):
        self.fd = fd
        self.boundary = True
        self.code_bytes = code_bytes
        self.data_bytes = data_bytes

    def call(self, payload, data, response_bytes):
        if (
            not self.boundary
            or len(payload) > self.code_bytes
            or len(data) != self.data_bytes
        ):
            raise ValueError("Invalid session state or block size")
        self.boundary = False
        if os.write(self.fd, b"S") != 1 or exact(self.fd, 1, 3) != b"S":
            raise RuntimeError("Fast session handshake failed")
        block = payload.ljust(self.code_bytes, b"\0") + data
        for offset in range(0, len(block), 64):
            chunk = block[offset : offset + 64]
            if os.write(self.fd, chunk) != len(chunk):
                raise OSError("Incomplete upload")
            if exact(self.fd, len(chunk), 3) != chunk:
                raise RuntimeError(f"RAM mismatch at {offset}; execution withheld")
        if os.write(self.fd, b"G") != 1:
            raise OSError("Incomplete commit")
        response = exact(self.fd, response_bytes, 300)
        if exact(self.fd, 2, 3) != b"FN":
            raise RuntimeError("Payload return marker missing")
        self.boundary = True
        return response

    def close(self):
        if self.boundary:
            if os.write(self.fd, b"X") != 1:
                raise OSError("Incomplete exit command")
        speed(self.fd, termios.B9600)
        if exact(self.fd, 2, 15) != b"FS":
            raise RuntimeError("9600 restoration not confirmed; stop all uploads")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--overwrite-floppy", action="store_true", required=True)
    parser.add_argument("--tracks", type=int, default=160)
    parser.add_argument("--probe-only", action="store_true")
    args = parser.parse_args()
    stop_requested = False

    def request_stop(signum, frame):
        nonlocal stop_requested
        stop_requested = True

    signal.signal(signal.SIGINT, request_stop)
    image = args.image.read_bytes()
    if len(image) != 1474560 or not 1 <= args.tracks <= 160:
        parser.error("Requires a 1.44 MB image and 1..160 tracks")
    args.output.mkdir(parents=True, exist_ok=False)
    report = {
        "success": False,
        "image_sha256": hashlib.sha256(image).hexdigest(),
        "baud": 115200,
        "tracks": [],
        "probe_only": args.probe_only,
    }

    def save():
        (args.output / "result.json").write_text(json.dumps(report, indent=2) + "\n")

    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        probe = build("probe.asm", work / "probe.bin")
        loader = build("floppy_fast_session.asm", work / "loader.bin")
        mapper = build("map.asm", work / "map.bin")
        payloads = {}
        for track in range(args.tracks if not args.probe_only else 0):
            cylinder, head = divmod(track, 2)
            for kind in ("read", "write", "format"):
                payloads[track, kind] = build(
                    "floppy_id.asm",
                    work / f"{track}-{kind}.bin",
                    READ_DATA=1,
                    DMA_TRANSFER=1,
                    POSITION=1,
                    CYLINDER=cylinder,
                    HEAD=head,
                    SECTOR=1,
                    SECTORS=18,
                    HEAD_LOAD=254,
                    SPIN=300000,
                    SEEK_SPIN=10000,
                    SEEK_RETRIES=240,
                    WRITE_TRACK=int(kind == "write"),
                    FORMAT_TRACK=int(kind == "format"),
                )
        fd = os.open(args.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        session = None
        try:
            send.configure(fd)
            send.transfer(fd, mapper, execute=True)
            snapshot = exact(fd, 1296, 5)
            (args.output / "map.bin").write_bytes(snapshot)
            report["map"] = validate_map(
                snapshot, scratch_regions=((0x20000, 0x22400), (0x24000, 0x24400))
            )
            send.transfer(fd, loader, execute=True)
            session = FastSession(fd)
            speed(fd, termios.B115200)
            started = time.monotonic()
            if session.call(probe, image[:TRACK_BYTES], 4) != b"OK\r\n":
                raise RuntimeError("Relocated probe failed")
            report["initial_fast_probe"] = True
            report["initial_fast_probe_seconds"] = time.monotonic() - started
            readback = bytearray()
            for track in range(args.tracks if not args.probe_only else 0):
                if stop_requested:
                    raise InterruptedError("Stopped at a verified track boundary")
                expected = image[track * TRACK_BYTES : (track + 1) * TRACK_BYTES]
                record = {
                    "track": track,
                    "cylinder": track // 2,
                    "head": track % 2,
                    "attempts": [],
                }
                report["tracks"].append(record)
                save()
                for attempt in range(1, 4):
                    entry = {"attempt": attempt}
                    record["attempts"].append(entry)
                    raw = session.call(
                        payloads[track, "write"], expected, 46 + TRACK_BYTES
                    )
                    (args.output / f"{track:03}-write-{attempt}.bin").write_bytes(
                        raw[:46]
                    )
                    entry["write"] = decode(raw, "write")
                    if raw[46:] != expected:
                        raise RuntimeError("Staged data changed during write")
                    save()
                    if entry["write"]["success"]:
                        for read_attempt in range(1, 4):
                            raw = session.call(
                                payloads[track, "read"],
                                bytes(TRACK_BYTES),
                                46 + TRACK_BYTES,
                            )
                            entry.setdefault("reads", []).append(decode(raw, "read"))
                            (
                                args.output
                                / f"{track:03}-read-{attempt}-{read_attempt}.bin"
                            ).write_bytes(raw[:46])
                            save()
                            if entry["reads"][-1]["success"] and raw[46:] == expected:
                                readback.extend(raw[46:])
                                record["verified"] = True
                                break
                        if record.get("verified"):
                            break
                    if attempt < 3:
                        raw = session.call(
                            payloads[track, "format"], bytes(TRACK_BYTES), 46 + 72
                        )
                        entry["format"] = decode(raw, "format")
                        (args.output / f"{track:03}-format-{attempt}.bin").write_bytes(
                            raw
                        )
                        save()
                if not record.get("verified"):
                    raise RuntimeError(
                        f"Track {track} could not be written and verified"
                    )
                (args.output / "readback.img").write_bytes(readback)
                report["verified_bytes"] = len(readback)
                save()
                print(
                    f"Track {track + 1}/{args.tracks} written and verified", flush=True
                )
            report["readback_sha256"] = hashlib.sha256(readback).hexdigest()
            report["full_image_verified"] = (
                len(readback) == len(image) and readback == image
            )
            report["success"] = True
        except Exception as error:
            report["error"] = str(error)
            raise
        finally:
            try:
                if session is not None:
                    session.close()
                    send.transfer(fd, probe, execute=True)
                    report["return_probe"] = exact(fd, 4, 3).decode("ascii")
                    if report["return_probe"] != "OK\r\n":
                        raise RuntimeError("Final 9600 probe failed")
            except Exception as error:
                report["success"] = False
                report["recovery_error"] = str(error)
                raise
            finally:
                os.close(fd)
                save()
                print(
                    json.dumps(
                        {k: v for k, v in report.items() if k != "tracks"}, indent=2
                    ),
                    flush=True,
                )


if __name__ == "__main__":
    main()
