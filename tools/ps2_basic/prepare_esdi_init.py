"""Build all initialization experiments offline; never open a hardware port."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

from esdi_init_profiles import PROFILES, definitions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--reference-image", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    source = Path(__file__).parent
    records = []
    for name in PROFILES:
        for backend in ("basic", "monitor"):
            path = args.output / f"{name}.{backend}.bin"
            command = ["nasm", "-f", "bin"]
            if backend == "monitor":
                command += ["-p", str(source / "monitor_output.inc")]
            defs = definitions(name)
            command += [f"-D{k}={v}" for k, v in defs.items()]
            command += [str(source / "esdi_info.asm"), "-o", str(path)]
            subprocess.run(command, check=True)
            data = path.read_bytes()
            if backend == "basic" and len(data) != 1024:
                raise ValueError("Invalid BASIC payload size")
            records.append(
                {
                    "profile": name,
                    "backend": backend,
                    "definitions": defs,
                    "file": path.name,
                    "bytes": len(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                }
            )
    dos_path = args.output / "ESDIBIOS.COM"
    subprocess.run(
        ["nasm", "-f", "bin", str(source / "esdi_bios_probe.asm"), "-o", str(dos_path)],
        check=True,
    )
    report = {
        "hardware_executed": False,
        "payloads": records,
        "dos_probe": {
            "file": dos_path.name,
            "bytes": dos_path.stat().st_size,
            "sha256": hashlib.sha256(dos_path.read_bytes()).hexdigest(),
        },
    }
    if args.reference_image:
        data = args.reference_image.read_bytes()
        (args.output / "REFDISK.IMG").write_bytes(data)
        report["reference_disk"] = {
            "file": "REFDISK.IMG",
            "source": "https://www.ardent-tool.com/disks/rf7080a.zip",
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }
    (args.output / "manifest.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"Built {len(records)} payloads in {args.output}")


if __name__ == "__main__":
    main()
