"""Recreate repaired copy from the exact original; never overwrite either file."""

import argparse
import hashlib
import json
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("original", type=Path)
p.add_argument("output", type=Path)
a = p.parse_args()
patch = json.loads(Path(__file__).with_name("patch.json").read_text())
data = bytearray(a.original.read_bytes())
if hashlib.sha256(data).hexdigest() != patch["original_sha256"]:
    raise ValueError("Original image hash mismatch")
for change in patch["changes"]:
    offset = change["offset"]
    if data[offset] != change["before"]:
        raise ValueError("Unexpected original byte")
    data[offset] = change["after"]
if hashlib.sha256(data).hexdigest() != patch["repaired_sha256"]:
    raise ValueError("Repaired image hash mismatch")
with a.output.open("xb") as f:
    f.write(data)
print(patch["repaired_sha256"])
