"""Read PC004's 70 MiB HDD at 115200, using 64 KiB RAM batches.

No HDD writes. CRC-checked batches are appended and fsynced before a journal
commit. Resume validates every saved batch and the known MBR. SIGINT stops at
a batch boundary and returns the serial receiver to 9600.
"""

import argparse
import hashlib
import json
import os
import signal
import struct
import tempfile
import termios
import time
import zlib
from pathlib import Path

import send
from run_baud_test import exact, speed
from run_regions import validate_map
from write_floppy_image import FastSession, build

TOTAL = 143360
BATCH = 128
MBR_SHA = "5b256240a023b79116ed825567329f994446f84a69b45700888c3f49da709a3c"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def expand(encoded, expected):
    data = bytearray()
    i = 0
    while i < len(encoded):
        value = encoded[i]
        i += 1
        if value == 255:
            if i + 3 > len(encoded):
                raise ValueError("Truncated RLE token")
            count = int.from_bytes(encoded[i : i + 2], "little")
            if not count or len(data) + count > expected:
                raise ValueError("Invalid RLE extent")
            data.extend(bytes([encoded[i + 2]]) * count)
            i += 3
        else:
            data.append(value)
        if len(data) > expected:
            raise ValueError("RLE overflow")
    if len(data) != expected:
        raise ValueError("RLE decoded length mismatch")
    return bytes(data)


class ImageSession(FastSession):
    def read_batch(self, payload, lba, count):
        if not self.boundary or len(payload) > self.code_bytes:
            raise ValueError("Invalid fast-session state")
        self.boundary = False
        if os.write(self.fd, b"S") != 1 or exact(self.fd, 1, 3) != b"S":
            raise ValueError("Fast handshake failed")
        block = payload.ljust(self.code_bytes, b"\0")
        for offset in range(0, len(block), 64):
            chunk = block[offset : offset + 64]
            if (
                os.write(self.fd, chunk) != len(chunk)
                or exact(self.fd, len(chunk), 3) != chunk
            ):
                raise ValueError("RAM upload echo mismatch")
        if os.write(self.fd, b"G") != 1:
            raise OSError("Incomplete commit")
        header = exact(self.fd, 24, 240)
        length = struct.unpack_from("<I", header, 20)[0]
        if header[:4] != b"HDR1" or not 1 <= length <= count * 512 * 4:
            raise ValueError("Invalid RLE header")
        raw = header + exact(self.fd, length, 120)
        if exact(self.fd, 2, 3) != b"FN":
            raise ValueError("Fast return marker missing")
        self.boundary = True
        return decode(raw, lba, count), length


def decode(raw, start, count):
    if len(raw) < 24:
        raise ValueError("Wrong batch response length")
    magic, lba, sectors, status, reserved, ax, flags, crc, length = struct.unpack(
        "<4sIHBBHHII", raw[:24]
    )
    encoded = raw[24:]
    data = expand(encoded, count * 512)
    if (magic, lba, sectors, reserved, length) != (
        b"HDR1",
        start,
        count,
        0,
        len(encoded),
    ):
        raise ValueError("Batch framing/extent mismatch")
    if status or flags & 1 or ax >> 8:
        raise ValueError(
            f"HDD read refused/failed: status={status}, AX={ax:04X}, flags={flags:04X}, LBA={start}"
        )
    if zlib.crc32(data) != crc:
        raise ValueError(f"Serial CRC32 mismatch at LBA {start}")
    return data


def resume(image_path, journal_path):
    entries = []
    end = 0
    if journal_path.exists():
        with image_path.open("rb") as image:
            for line in journal_path.read_text().splitlines():
                entry = json.loads(line)
                if entry["lba"] != end or entry["sectors"] != min(BATCH, TOTAL - end):
                    raise ValueError("Non-contiguous image journal")
                data = image.read(entry["sectors"] * 512)
                if len(data) != entry["sectors"] * 512 or sha(data) != entry["sha256"]:
                    raise ValueError("Saved image batch does not match journal")
                entries.append(entry)
                end += entry["sectors"]
    if image_path.exists():
        if image_path.stat().st_size < end * 512:
            raise ValueError("Image shorter than journal")
        # Only discard a tail that was not committed to the journal.
        with image_path.open("r+b") as image:
            image.truncate(end * 512)
    return entries, end


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-batches", type=int)
    args = parser.parse_args()
    root = args.output
    root.mkdir(parents=True, exist_ok=True)
    (root / ".gitignore").write_text("disk.img\n")
    image_path, journal_path = root / "disk.img", root / "batches.jsonl"
    entries, start = resume(image_path, journal_path)
    stopped = False

    def stop(signum, frame):
        nonlocal stopped
        stopped = True

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    report = dict(
        process_id=os.getpid(),
        baud=115200,
        total_sectors=TOTAL,
        sector_bytes=512,
        batch_sectors=BATCH,
        verified_bytes=start * 512,
        complete=False,
        hdd_writes=False,
        started_unix=time.time(),
    )

    def save():
        tmp = root / "result.tmp"
        tmp.write_text(json.dumps(report, indent=2) + "\n")
        tmp.replace(root / "result.json")

    save()
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        mapper = build("map.asm", work / "map.bin")
        probe = build("probe.asm", work / "probe.bin")
        loader = build(
            "floppy_fast_session.asm",
            work / "loader.bin",
            CODE_BYTES=2048,
            STAGE_BYTES=0,
        )
        (root / "loader.bin").write_bytes(loader)
        fd = os.open(args.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        session = None
        try:
            send.configure(fd)
            send.transfer(fd, mapper, execute=True)
            mapping = exact(fd, 1296, 5)
            (root / "map.bin").write_bytes(mapping)
            report["map"] = validate_map(
                mapping, scratch_regions=((0x24000, 0x24800), (0x50000, 0x60000))
            )
            if report["map"]["registers"]["entry_offset"] != 0x949:
                raise ValueError("Wrong receiver entry")
            send.transfer(fd, loader, execute=True)
            session = ImageSession(fd, code_bytes=2048, data_bytes=0)
            speed(fd, termios.B115200)
            if session.call(probe, b"", 4) != b"OK\r\n":
                raise ValueError("Fast-session return test failed")

            def read(lba, count):
                payload = build(
                    "esdi_image_batch.asm",
                    work / "batch.bin",
                    max_bytes=2048,
                    START_LBA=lba,
                    SECTORS=count,
                )
                return session.read_batch(payload, lba, count)

            # Bind every session, including resumes, to the previously captured disk.
            identity, _ = read(0, 32)
            if sha(identity[:512]) != MBR_SHA:
                raise ValueError("Disk MBR differs from the qualified PC004 disk")
            report["mbr_identity_verified"] = True
            run_start = time.monotonic()
            run_bytes = 0
            with image_path.open("ab") as image, journal_path.open("a") as journal:
                for batch_number, lba in enumerate(range(start, TOTAL, BATCH)):
                    if stopped or (
                        args.max_batches is not None
                        and batch_number >= args.max_batches
                    ):
                        break
                    count = min(BATCH, TOTAL - lba)
                    before = time.monotonic()
                    data, wire_bytes = read(lba, count)
                    if lba == 0 and data[: len(identity)] != identity:
                        raise ValueError("Initial independent reads disagree")
                    image.write(data)
                    image.flush()
                    os.fsync(image.fileno())
                    entry = dict(
                        lba=lba,
                        sectors=count,
                        wire_bytes=wire_bytes,
                        sha256=sha(data),
                        crc32=f"{zlib.crc32(data):08x}",
                        seconds=time.monotonic() - before,
                    )
                    journal.write(json.dumps(entry) + "\n")
                    journal.flush()
                    os.fsync(journal.fileno())
                    entries.append(entry)
                    report["verified_bytes"] = (lba + count) * 512
                    run_bytes += len(data)
                    report["bytes_per_second"] = run_bytes / (
                        time.monotonic() - run_start
                    )
                    report["eta_seconds"] = (
                        TOTAL * 512 - report["verified_bytes"]
                    ) / report["bytes_per_second"]
                    save()
                    print(
                        f"{report['verified_bytes']}/{TOTAL * 512} bytes ({100 * report['verified_bytes'] / (TOTAL * 512):.2f}%), {report['bytes_per_second']:.0f} B/s, ETA {report['eta_seconds'] / 60:.1f} min",
                        flush=True,
                    )
            report["complete"] = report["verified_bytes"] == TOTAL * 512
            if report["complete"]:
                # Independently reread every committed batch from the local file.
                resume(image_path, journal_path)
                with image_path.open("rb") as image:
                    report["image_sha256"] = hashlib.file_digest(
                        image, "sha256"
                    ).hexdigest()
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
                        raise ValueError("9600 return probe failed")
            except Exception as error:
                report["recovery_error"] = str(error)
                raise
            finally:
                os.close(fd)
                report["finished_unix"] = time.time()
                save()
                print(json.dumps(report, indent=2), flush=True)


if __name__ == "__main__":
    main()
