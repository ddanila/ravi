"""Write/verify up to six adjacent floppy tracks per bounded RAM call.

Keeps the motor on and heads positioned between operations inside each batch.
Always returns drive 0 to cylinder zero, stops motors, restores DMA, then
returns readback data. No HDD I/O. Verified prefixes can resume an image write.
"""

import argparse
import hashlib
import json
import os
import signal
import tempfile
import termios
import time
from pathlib import Path

import send
from run_baud_test import exact, speed
from run_regions import validate_map
from write_floppy_image import TRACK_BYTES, FastSession, build


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--verified-prefix", type=Path)
    parser.add_argument("--overwrite-floppy", action="store_true", required=True)
    parser.add_argument("--probe-only", action="store_true")
    args = parser.parse_args()
    stop_requested = False

    def request_stop(signum, frame):
        nonlocal stop_requested
        stop_requested = True

    signal.signal(signal.SIGINT, request_stop)
    image = args.image.read_bytes()
    if len(image) != 1474560:
        parser.error("Only 1.44 MB images supported")
    prefix = args.verified_prefix.read_bytes() if args.verified_prefix else b""
    if (
        len(prefix) > len(image)
        or len(prefix) % TRACK_BYTES
        or prefix != image[: len(prefix)]
    ):
        parser.error(
            "Prefix must consist of verified complete tracks matching this image"
        )
    start_track = len(prefix) // TRACK_BYTES // 6 * 6
    readback = bytearray(prefix[: start_track * TRACK_BYTES])
    args.output.mkdir(parents=True, exist_ok=False)
    report = {
        "success": False,
        "image_sha256": hashlib.sha256(image).hexdigest(),
        "baud": 115200,
        "batch_tracks": 6,
        "first_track": start_track,
        "verified_prefix": str(args.verified_prefix) if args.verified_prefix else None,
        "batches": [],
        "probe_only": args.probe_only,
    }

    def save():
        (args.output / "result.json").write_text(json.dumps(report, indent=2) + "\n")

    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        mapper = build("map.asm", work / "map.bin")
        probe = build("probe.asm", work / "probe.bin")
        loader = build(
            "floppy_fast_session.asm",
            work / "loader.bin",
            CODE_BYTES=2048,
            STAGE_SEG="0x3000",
            STAGE_BYTES=55296,
        )
        programs = {}
        for track in range(start_track, 160, 6):
            n = min(6, 160 - track)
            programs[track] = build(
                "floppy_id.asm",
                work / f"{track}.bin",
                max_bytes=2048,
                READ_DATA=1,
                DMA_TRANSFER=1,
                POSITION=1,
                CYLINDER=track // 2,
                HEAD=0,
                SECTOR=1,
                SECTORS=18,
                HEAD_LOAD=254,
                SPIN=300000,
                SEEK_SPIN=10000,
                SEEK_RETRIES=240,
                WRITE_TRACK=1,
                BATCH_TRACKS=n,
            )
        fd = os.open(args.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        session = None
        try:
            send.configure(fd)
            send.transfer(fd, mapper, execute=True)
            snapshot = exact(fd, 1296, 5)
            (args.output / "map.bin").write_bytes(snapshot)
            report["map"] = validate_map(
                snapshot,
                scratch_regions=(
                    (0x20000, 0x22400),
                    (0x24000, 0x24800),
                    (0x30000, 0x3D800),
                ),
            )
            send.transfer(fd, loader, execute=True)
            session = FastSession(fd, code_bytes=2048, data_bytes=55296)
            speed(fd, termios.B115200)
            started = time.monotonic()
            if session.call(probe, image[:55296], 4) != b"OK\r\n":
                raise RuntimeError("Large staged RAM probe failed")
            report["staged_probe_seconds"] = time.monotonic() - started
            save()
            for track in range(start_track, 160, 6) if not args.probe_only else ():
                if stop_requested:
                    raise InterruptedError("Stopped at a verified batch boundary")
                n = min(6, 160 - track)
                expected = image[track * TRACK_BYTES : (track + n) * TRACK_BYTES]
                entry = {"first_track": track, "tracks": n, "success": False}
                report["batches"].append(entry)
                save()
                started = time.monotonic()
                raw = session.call(
                    programs[track], expected.ljust(55296, b"\0"), 48 + n * TRACK_BYTES
                )
                entry["seconds"] = time.monotonic() - started
                (args.output / f"{track:03}-status.bin").write_bytes(raw[:48])
                if raw[:4] != b"FDB1" or raw[47] != n:
                    raise RuntimeError("Invalid batch response")
                entry.update(
                    stage=raw[5],
                    fdc_result=raw[9:16].hex(),
                    verified_tracks=raw[46],
                    restored=raw[31:37] == raw[37:43] and raw[30] == 0,
                )
                if not entry["restored"] or raw[16] != 0x80 or raw[17] & 3:
                    raise RuntimeError("Batch controller cleanup failed")
                if (
                    raw[5] != 0
                    or raw[8] != 7
                    or raw[9] & 0xF8
                    or raw[10:12] != b"\0\0"
                    or raw[22:24] != (9216).to_bytes(2, "little")
                    or raw[43:45] != b"\xff\xff"
                    or raw[45] != 1
                    or raw[46] != n
                    or raw[48:] != expected
                ):
                    raise RuntimeError(
                        "Batch write/readback failed; no automatic replay"
                    )
                readback.extend(raw[48:])
                entry["success"] = True
                (args.output / "readback.img").write_bytes(readback)
                report["verified_bytes"] = len(readback)
                save()
                print(
                    f"Tracks {track + 1}-{track + n}/160 verified in {entry['seconds']:.2f}s",
                    flush=True,
                )
            report["readback_sha256"] = hashlib.sha256(readback).hexdigest()
            report["full_image_verified"] = readback == image
            report["success"] = args.probe_only or report["full_image_verified"]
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
                        raise RuntimeError("9600 return probe failed")
            except Exception as error:
                report["success"] = False
                report["recovery_error"] = str(error)
                raise
            finally:
                os.close(fd)
                save()
                print(
                    json.dumps(
                        {k: v for k, v in report.items() if k != "batches"}, indent=2
                    ),
                    flush=True,
                )


if __name__ == "__main__":
    main()
