"""Offline evidence extraction; inputs are unpacked archives, never hardware."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument(
    "cache", type=Path, help="directory containing ROMs and disk-files/"
)
args = parser.parse_args()
root = args.cache
names = [
    "15F6587.BIN",
    "04G3759.BIN",
    "90X8969.BIN",
    "90X8970.BIN",
    "disk-files/@DDFF.ADF",
    "disk-files/CDDFF.ADF",
    "disk-files/ESDI.DGS",
    "disk-files/LLFORMAT.COM",
    "disk-files/SC.EXE",
    "rf7080a/rf7080a.img",
]
blobs = {name: (root / name).read_bytes() for name in names}
manifest = {
    name: {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    for name, data in blobs.items()
}
even, odd = blobs["90X8970.BIN"], blobs["90X8969.BIN"]
assert len(even) == len(odd) == 16384
bios = bytes(value for pair in zip(even, odd) for value in pair)
assert bios[:3] == bytes.fromhex("55aa10")
cddff = blobs["disk-files/CDDFF.ADF"]
assert cddff[:2] == b"MZ"
header_size = int.from_bytes(cddff[8:10], "little") * 16
assert header_size == 512
# Disassemble only aligned code ranges, not tables or the whole ROM as code.
ranges = [
    ("BIOS AH=09 no-op", bios, 0x5A2, 0x5A7),
    ("BIOS AH=11 seek", bios, 0x6CF, 0x6E4),
    ("BIOS AX=1C0A configuration", bios, 0x760, 0x767),
    ("BIOS command handshake", bios, 0x8A6, 0x8EE),
    ("CDDFF planar ports (file offsets)", cddff, 0x356, 0x37B),
    ("CDDFF POS ROM address (file offsets)", cddff, 0x441, 0x44D),
    (
        "LLFORMAT query prerequisites (file offsets)",
        blobs["disk-files/LLFORMAT.COM"],
        0xECEA,
        0xED15,
    ),
    (
        "LLFORMAT format calls (file offsets)",
        blobs["disk-files/LLFORMAT.COM"],
        0xED42,
        0xED65,
    ),
]
excerpts = {}
for title, data, start, end in ranges:
    excerpts[title] = subprocess.run(
        ["ndisasm", "-b", "16", "-o", str(start), "-"],
        input=data[start:end],
        capture_output=True,
        check=True,
    ).stdout.decode("ascii")
print(json.dumps({"artifacts": manifest, "excerpts": excerpts}, indent=2))
