"""Apply the emulator-qualified PC004 boot repair, with sector compare guards."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import send
from run_regions import receive, validate_map


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", required=True)
    p.add_argument("--original", type=Path, required=True)
    p.add_argument("--patch", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--apply", action="store_true")
    a = p.parse_args()
    source = Path(__file__).parent
    original = a.original.read_bytes()
    patch = json.loads(a.patch.read_text())
    assert (
        hashlib.sha256(original).hexdigest()
        == patch["original_sha256"]
        == "655ad3736799535f96844b3fc9991cdbe12b0d30f1f32977b3a08753f948835e"
    )
    repaired = bytearray(original)
    for c in patch["changes"]:
        assert repaired[c["offset"]] == c["before"]
        repaired[c["offset"]] = c["after"]
    assert (
        hashlib.sha256(repaired).hexdigest()
        == patch["repaired_sha256"]
        == "f07508df1a95c6da716fc6cf1c20e2d68bf0eb7e855eb5fad67e7bfc0fe2e382"
    )
    assert {c["offset"] // 512 for c in patch["changes"]} == {38, 46, 49}
    a.output.mkdir(parents=True, exist_ok=False)
    report = {
        "apply": a.apply,
        "success": False,
        "sectors": {},
        "write_order": [46, 38, 49],
        "original_image_sha256": patch["original_sha256"],
    }

    def save():
        tmp = a.output / "result.tmp"
        tmp.write_text(json.dumps(report, indent=2) + "\n")
        tmp.replace(a.output / "result.json")

    def build(name, path, defines=()):
        subprocess.run(
            ["nasm", "-f", "bin", *defines, str(source / name), "-o", str(path)],
            check=True,
        )
        return path.read_bytes()

    save()
    # Existing read-only tool checks the installed BIOS, memory map and return path.
    subprocess.run(
        [
            sys.executable,
            str(source / "run_bios_read.py"),
            "--port",
            a.port,
            "--output",
            str(a.output / "identity"),
            "read-first",
        ],
        check=True,
    )
    assert (a.output / "identity/sector-0.bin").read_bytes() == original[:512]
    report["mbr_identity_verified"] = True
    save()
    fd = os.open(a.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        send.configure(fd)
        send.transfer(fd, build("map.asm", a.output / "map-payload.bin"), execute=True)
        mapping = receive(fd, length=1296)
        (a.output / "map.bin").write_bytes(mapping)
        report["map"] = validate_map(mapping, scratch_regions=((0x20000, 0x20200),))
        assert report["map"]["registers"]["entry_offset"] == 0x949
        for lba in (46, 38, 49):
            (a.output / f"expected-{lba}.bin").write_bytes(
                original[lba * 512 : (lba + 1) * 512]
            )

        def operation(lba, apply):
            tag = f"{lba}-" + ("write" if apply else "preflight")
            payload = build(
                "esdi_repair_sector.asm",
                a.output / f"{tag}.bin",
                [
                    f"-DLBA={lba}",
                    f"-DAPPLY={int(apply)}",
                    f'-DEXPECTED="{a.output.resolve()}/expected-{lba}.bin"',
                ],
            )
            send.transfer(fd, payload, execute=True)
            response = receive(fd, length=520, timeout=240)
            with (a.output / f"{tag}-response.bin").open("wb") as f:
                f.write(response)
                f.flush()
                os.fsync(f.fileno())
            report["sectors"][tag] = {
                "status": response[2],
                "bios_ax": response[4:6].hex(),
                "flags": response[6:8].hex(),
                "data_sha256": hashlib.sha256(response[8:]).hexdigest(),
            }
            save()
            assert response[:4] == b"RP" + bytes([0, int(apply)]), (
                f"{tag}: guarded operation failed; stop, no automatic retry"
            )
            expected = repaired if apply else original
            assert response[8:] == expected[lba * 512 : (lba + 1) * 512], (
                f"{tag}: full-sector verification failed"
            )
            print(f"{tag}: full 512 bytes verified", flush=True)

        # Save and verify all originals before the first write.
        for lba in (46, 38, 49):
            operation(lba, False)
        if a.apply:
            for lba in (46, 38, 49):
                operation(lba, True)
        probe = build("probe.asm", a.output / "probe.bin")
        send.transfer(fd, probe, execute=True)
        report["return_probe"] = receive(fd, length=4).decode("ascii")
        assert report["return_probe"] == "OK\r\n"
        report["success"] = True
    except Exception as e:
        report["error"] = str(e)
        raise
    finally:
        os.close(fd)
        save()
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
