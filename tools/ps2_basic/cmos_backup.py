"""Capture, seal and restore the fixed PC004 configuration without IBM media.

Restore defaults to a live, non-writing guard check. --apply is required to
write CMOS; it first makes a fresh backup and verifies every write. No automatic
reboot, POS programming or HDD access. Keep the RAVI boot disk available.
"""

import argparse
import binascii
import hashlib
import json
import os
import struct
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import send
from run_regions import receive, validate_map

SOURCE = Path(__file__).parent
FILES = ("main-cmos.bin", "extended-cmos.bin", "bios-identity.bin", "slot-ids.bin")
LENGTHS = (64, 2048, 16, 16)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def crc_checks(main, extended):
    return {
        "main": binascii.crc_hqx(main[0x10:0x32], 0xFFFF)
        == int.from_bytes(main[0x32:0x34], "big"),
        "extended": binascii.crc_hqx(extended[:0x161], 0xFFFF)
        == int.from_bytes(extended[0x161:0x163], "big"),
    }


def qualify(data):
    if any(len(data[n]) != size for n, size in zip(FILES, LENGTHS)):
        raise ValueError("Incomplete backup")
    main, extended = data[FILES[0]], data[FILES[1]]
    if not all(crc_checks(main, extended).values()):
        raise ValueError("Saved CMOS CRC does not validate")
    # Only the actual PC004 boot ROM and populated slots are qualified.
    if data[FILES[2]].hex() != "ea5be000f030332f33302f383700f84b":
        raise ValueError("Backup is not PC004's March 30 1987 BIOS")
    if data[FILES[3]] not in (
        struct.pack("<8H", first, *([0xFFFF] * 6), 0xDDFF) for first in (0xFCFF, 0xFFFF)
    ):
        raise ValueError("Backup hardware/slot inventory differs from PC004")
    if main[0x0A] & 0x7F != 0x26 or main[0x0B] not in (2, 3, 6, 7) or main[0x0F] != 0:
        raise ValueError("Unsupported RTC control or shutdown state")
    if main[0x13] & 1 or any(main[0x38:0x40]):
        raise ValueError("Password restoration is not qualified")
    for slot in range(8):
        if (
            extended[slot * 35 : slot * 35 + 2]
            != data[FILES[3]][slot * 2 : slot * 2 + 2]
        ):
            raise ValueError("Saved adapter records disagree with live inventory")


def seal(root):
    out = root / "backup"
    if out.exists():
        raise FileExistsError(out)
    records = {}
    for name in (
        "main-first",
        "main-second",
        "extended-first",
        "extended-second",
        "inventory",
    ):
        records[name] = json.loads((root / name / "result.json").read_text())
        if not records[name]["success"] or records[name]["return_probe"] != "OK\r\n":
            raise ValueError(f"Incomplete capture: {name}")
    main = (root / "main-first/cmos.bin").read_bytes()
    second = (root / "main-second/cmos.bin").read_bytes()
    extended = (root / "extended-first/extended-cmos.bin").read_bytes()
    second_ext = (root / "extended-second/extended-cmos.bin").read_bytes()
    if main[0x0E:] != second[0x0E:] or main[0x0A:0x0C] != second[0x0A:0x0C]:
        raise ValueError("Main CMOS configuration changed between captures")
    if extended != second_ext:
        raise ValueError("Extended CMOS changed between captures")
    for name in ("main-first", "main-second"):
        if records[name]["password_area_locked"]:
            raise ValueError("Password bytes are hidden; cannot label backup complete")
    identity = bytes.fromhex(records["main-first"]["bios_identity"])
    if identity.hex() != records["main-second"]["bios_identity"]:
        raise ValueError("BIOS identity changed")
    ids = b"".join(
        int(s["id"], 16).to_bytes(2, "little") for s in records["inventory"]["slots"]
    )
    data = dict(zip(FILES, (main, extended, identity, ids)))
    qualify(data)
    manifest = {
        "schema": "ravi.pc004.cmos.v1",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "files": {
            name: {"bytes": len(blob), "sha256": sha(blob)}
            for name, blob in data.items()
        },
        "double_capture_configuration_equal": True,
        "main_changed_offsets": [i for i in range(64) if main[i] != second[i]],
        "all_64_main_bytes_accessible": True,
        "password_area_locked": False,
        "crc": {
            "algorithm": "CRC-16/CCITT, polynomial 1021h, init FFFFh, no reflection or xorout; stored big-endian",
            "main": {
                "range": "10h..31h",
                "stored_at": "32h..33h",
                "value": main[50:52].hex(),
            },
            "extended": {
                "range": "000h..160h",
                "stored_at": "161h..162h",
                "value": extended[353:355].hex(),
                "scope": "Qualified for this PC004 snapshot; not a universal PS/2 layout",
            },
            "valid": crc_checks(main, extended),
        },
        "restore_policy": {
            "extended": "Restore all 2048 bytes, with byte readback; CRC copied unchanged.",
            "main": "Restore writable bytes, including snapshot clock; RTC C/D are read-only and skipped. B is written last to unfreeze the clock.",
            "hardware": "Require the same BIOS identity and the same adapter IDs in the same slots. No live POS programming; reboot applies saved configuration.",
            "nmi": "Normal post-boot RAVI policy: NMI enabled on exit, index 0Dh. Port70 mask is write-only; no false readback claim.",
            "limitation": "This preserves the current configuration, including unresolved memory/disk POST faults. It does not repair hardware or replace a failing battery.",
        },
    }
    out.mkdir()
    for name, blob in data.items():
        (out / name).write_bytes(blob)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def capture(port, root):
    root.mkdir(parents=True, exist_ok=False)
    for name, op in (
        ("main-first", "cmos"),
        ("main-second", "cmos"),
        ("extended-first", "nvram"),
        ("extended-second", "nvram"),
    ):
        subprocess.run(
            [
                sys.executable,
                str(SOURCE / "run_bios_read.py"),
                "--port",
                port,
                "--output",
                str(root / name),
                op,
            ],
            check=True,
        )
    subprocess.run(
        [
            sys.executable,
            str(SOURCE / "run_inventory.py"),
            "--port",
            port,
            "--output",
            str(root / "inventory"),
        ],
        check=True,
    )
    return seal(root)


def load(backup):
    manifest = json.loads((backup / "manifest.json").read_text())
    if manifest.get("schema") != "ravi.pc004.cmos.v1":
        raise ValueError("Unknown backup format")
    data = {name: (backup / name).read_bytes() for name in FILES}
    for name, blob in data.items():
        if manifest["files"][name] != {"bytes": len(blob), "sha256": sha(blob)}:
            raise ValueError(f"Backup hash/length mismatch: {name}")
    qualify(data)
    return data


def build_restore(work, data, kind, start=0, apply=False):
    for name, blob in data.items():
        (work / name).write_bytes(blob)
    chunk = data[FILES[0]] if kind else data[FILES[1]][start : start + 512]
    (work / "chunk.bin").write_bytes(chunk)
    output = work / "restore.bin"
    subprocess.run(
        [
            "nasm",
            "-f",
            "bin",
            f"-DKIND={kind}",
            f"-DSTART={start}",
            f"-DAPPLY={int(apply)}",
            f'-DDATA_FILE="{work / "chunk.bin"}"',
            f'-DIDENTITY_FILE="{work / FILES[2]}"',
            f'-DIDS_FILE="{work / FILES[3]}"',
            str(SOURCE / "cmos_restore.asm"),
            "-o",
            str(output),
        ],
        check=True,
    )
    return output.read_bytes()


def restore(port, backup, output, apply):
    data = load(backup)
    output.mkdir(parents=True, exist_ok=False)
    # A raw pre-restore snapshot can be taken even if the current CMOS CRC is
    # invalid; do not require sealing it as a valid restoration profile.
    if apply:
        for name, op in (("before-main", "cmos"), ("before-extended", "nvram")):
            subprocess.run(
                [
                    sys.executable,
                    str(SOURCE / "run_bios_read.py"),
                    "--port",
                    port,
                    "--output",
                    str(output / name),
                    op,
                ],
                check=True,
            )
            before = json.loads((output / name / "result.json").read_text())
            if not before["success"]:
                raise ValueError("Pre-restore capture refused")
    report = {
        "apply": apply,
        "success": False,
        "steps": [],
        "backup": str(backup.resolve()),
    }
    with tempfile.TemporaryDirectory() as temporary:
        work = Path(temporary)

        def build(name):
            path = work / "probe.bin"
            subprocess.run(
                ["nasm", "-f", "bin", str(SOURCE / name), "-o", str(path)], check=True
            )
            return path.read_bytes()

        fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            send.configure(fd)
            send.transfer(fd, build("map.asm"), execute=True)
            snapshot = receive(fd, length=1296)
            (output / "map.bin").write_bytes(snapshot)
            mapping = validate_map(snapshot, scratch_regions=())
            if mapping["registers"]["entry_offset"] != 0x949:
                raise ValueError("Requires PC004 RAVI boot receiver")
            steps = (
                [(0, n) for n in range(0, 2048, 512)] + [(1, 0)] if apply else [(0, 0)]
            )
            for kind, start in steps:
                payload = build_restore(work, data, kind, start, apply)
                (output / f"payload-{kind}-{start:04x}.bin").write_bytes(payload)
                send.transfer(fd, payload, execute=True)
                result = receive(fd, length=8)
                report["steps"].append(
                    {
                        "kind": kind,
                        "start": start,
                        "response": result.hex(),
                        "payload_sha256": sha(payload),
                    }
                )
                (output / "result.json").write_text(json.dumps(report, indent=2) + "\n")
                expected = b"CRS1" + bytes([0, kind]) + struct.pack("<H", start)
                if result != expected:
                    raise ValueError(
                        f"Restore guard/readback failed: {result.hex()}; no automatic retry or reboot"
                    )
            send.transfer(fd, build("probe.asm"), execute=True)
            report["return_probe"] = receive(fd).decode("ascii")
            if report["return_probe"] != "OK\r\n":
                raise ValueError("Receiver return probe failed")
            report["success"] = not apply
        except Exception as error:
            report["error"] = str(error)
            raise
        finally:
            os.close(fd)
            (output / "result.json").write_text(json.dumps(report, indent=2) + "\n")
    if apply:
        # A second independent capture verifies the whole persistent image.
        try:
            capture(port, output / "after")
            restored = load(output / "after/backup")
            if (
                restored[FILES[0]][14:] != data[FILES[0]][14:]
                or (restored[FILES[0]][10] & 0x7F) != (data[FILES[0]][10] & 0x7F)
                or restored[FILES[0]][11] != data[FILES[0]][11]
                or restored[FILES[1]] != data[FILES[1]]
            ):
                raise ValueError("Whole-image post-restore verification failed")
            report["success"] = True
        except Exception as error:
            report["error"] = str(error)
            raise
        finally:
            report["whole_image_verified"] = report["success"]
            (output / "result.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    cap = sub.add_parser("capture")
    cap.add_argument("--port", required=True)
    cap.add_argument("--output", type=Path, required=True)
    pack = sub.add_parser("seal")
    pack.add_argument("capture_directory", type=Path)
    rest = sub.add_parser("restore")
    rest.add_argument("--port", required=True)
    rest.add_argument("--backup", type=Path, required=True)
    rest.add_argument("--output", type=Path, required=True)
    rest.add_argument(
        "--apply",
        action="store_true",
        help="Write CMOS; default only checks target guards",
    )
    args = parser.parse_args()
    if args.command == "capture":
        print(json.dumps(capture(args.port, args.output), indent=2))
    elif args.command == "seal":
        print(json.dumps(seal(args.capture_directory), indent=2))
    else:
        restore(args.port, args.backup, args.output, args.apply)


if __name__ == "__main__":
    main()
