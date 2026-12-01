"""Reproduce PC004's static ESDI audit from explicitly identified archive binaries.

No serial access or hardware execution. Inputs are extracted IBM archive files;
this script records byte evidence and dispatch tables, not a general disassembler.
"""

import argparse
import hashlib
import json
from pathlib import Path

ROM_HASHES = {
    "15F6587.BIN": "ef9a537b6abd13d3dbc9cb9fe71e31c709a915a29563265b204329e6736ac6ec",
    "04G3759.BIN": "b0696fa0fee175caa029896a2df8f9791957afa83ed565dd77ea736f86e22319",
}

ARCHIVE_HASHES = {
    "90X8969.BIN": "20e2d10c23f6bc011da7b94749da1d9b14f244728454b7806513aea5371bead7",
    "90X8970.BIN": "31f63bbbd3ed8d96383f5700f21ca96fca9105f2b759645a3777eec1778fe51c",
    "ESDI.DGS": "b4d068c9da5f620b1d72ba414cc49dd07264faa3834dd9621609b11146032fac",
}

# Offsets in revision 0004. Interpretations were traced through IBM firmware,
# its BIOS extension, ESDI.DGS and the ESDI interface specification.
EVIDENCE = [
    (
        0x0C59,
        "1210667406400e",
        "POST calls ECC register self-test and selects diagnostic 06h on failure",
    ),
    (
        0x1259,
        "c22082208220822155555555aaaaaaaa",
        "ECC parameter tables for normal operation, correction, and two POST vectors",
    ),
    (
        0x1E77,
        "c0d075d018797174c8f374c4f378447b047a08e6fcec13fc33540144c6f3daf518dbee",
        "Correction routine clocks syndrome bits into ECC registers using C6h/C7h",
    ),
    (
        0x1E9A,
        "90125c120d077546107547007e107f3f787174c0f27871797274c2f2e360",
        "Correction loads alternate ECC parameters and clocks C2h until low readback is zero",
    ),
    (
        0x1FA5,
        "78737941e2f70990407174c4f07b037a0874c6f0dafde2f709dbf490407174c0f022",
        "ECC readout samples four bytes with eight strobes between subsequent bytes",
    ),
    (
        0x0179,
        "1206305033",
        "Initialization requires Command Complete before requesting configuration",
    ),
    (
        0x01A2,
        "120f25b3783de292e4f2",
        "Configuration routine carry result becomes cached validity bit 4",
    ),
    (
        0x0630,
        "e590209704a2e08002a2e122",
        "Command Complete reads P1.0 or P1.1 for selected drive",
    ),
    (
        0x074A,
        "752200c0d075d0187a03",
        "Configuration transaction clears interface flags and allows three attempts",
    ),
    (
        0x07CC,
        "12083c4023d2201207f8",
        "Serial command transmit, then response receive and parity checking",
    ),
    (
        0x0F98,
        "12074a400b7828e6f30809e6f3091822d0e0d0e022",
        "Configuration helper propagates transaction failure out of its caller",
    ),
    (0x2100, "783de220e4030221a9", "Invalid cached configuration branches to 16h"),
    (0x21A9, "74168038", "Generate device error 16h"),
    (
        0x235F,
        "e54c648260d079097409f30978677f10e2f30809dffa",
        "Device status copies sixteen cached bytes",
    ),
    (
        0x2375,
        "780de2c0e0120630d0e092e0",
        "Device status refreshes Command Complete bit from input",
    ),
    (
        0x360C,
        "e54c648260024144120d9b4167",
        "Adapter diagnostic subfunction 6 calls interface wrap routine",
    ),
    (0x0DB9, "75f01e020f15", "Wrap precheck exits with diagnostic code 1Eh"),
]


def describe(path):
    data = path.read_bytes()
    return data, {
        "filename": path.name,
        "length": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "byte_sum_mod_256": sum(data) & 255,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rom-directory", type=Path, required=True)
    parser.add_argument("--bios-directory", type=Path, required=True)
    parser.add_argument("--diagnostic", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = {
        "kind": "offline_archive_audit",
        "installed_rom_byte_identity_verified": False,
    }
    roms = {}
    report["roms"] = []
    for name, expected in ROM_HASHES.items():
        data, info = describe(args.rom_directory / name)
        if info["sha256"] != expected:
            raise ValueError(f"Unrecognized archive ROM: {name}")
        roms[name] = data
        report["roms"].append(info)
    old, new = roms.values()
    evidence = []
    for offset, expected, meaning in EVIDENCE:
        actual = old[offset : offset + len(bytes.fromhex(expected))]
        if actual.hex() != expected:
            raise ValueError(f"Evidence mismatch at {offset:04X}")
        evidence.append(
            {
                "offset_hex": f"{offset:04X}",
                "bytes": actual.hex(" "),
                "interpretation": meaning,
            }
        )
    report["revision_0004_evidence"] = evidence
    report["dispatch_table"] = [
        {
            "command_hex": f"{i:02X}",
            "flags_hex": f"{old[0x24E3 + i * 3]:02X}",
            "handler_hex": f"{int.from_bytes(old[0x24E4 + i * 3 : 0x24E6 + i * 3], 'big'):04X}",
        }
        for i in range(24)
    ]
    report["configuration_requests_hex"] = [
        "3100",
        "3300",
        "3600",
        "3000",
        "3700",
        "3800",
        "3500",
    ]
    report["revision_comparisons"] = [
        {
            "start_hex": f"{start:04X}",
            "end_exclusive_hex": f"{end:04X}",
            "identical": old[start:end] == new[start:end],
        }
        for start, end in [
            (0x120, 0x227),
            (0xF25, 0xFAD),
            (0x235F, 0x2398),
            (0xD9B, 0xF25),
            (0x2100, 0x2109),
        ]
    ]
    report["revision_0007_difference"] = (
        "Additional delay after transfer-acknowledge timeout at 088Fh; Command Complete gate remains"
    )
    bios_parts = []
    for name in ("90X8969.BIN", "90X8970.BIN"):
        data, info = describe(args.bios_directory / name)
        if info["sha256"] != ARCHIVE_HASHES[name]:
            raise ValueError(f"Unrecognized archive BIOS: {name}")
        bios_parts.append(data)
        report.setdefault("bios_parts", []).append(info)
    bios = bytearray(len(bios_parts[0]) * 2)
    bios[0::2], bios[1::2] = bios_parts[1], bios_parts[0]
    if bios[:3] != bytes.fromhex("55aa10") or len(bios) != 32768:
        raise ValueError("Unexpected interleaved BIOS")
    report["bios_interleave"] = (
        "90X8970 at even byte addresses, 90X8969 at odd addresses"
    )
    report["bios_int13_handlers"] = [
        f"{int.from_bytes(bios[0x474 + 2 * i : 0x476 + 2 * i], 'little'):04X}"
        for i in range(29)
    ]
    report["bios_int13_1c_handlers"] = [
        f"{int.from_bytes(bios[0x709 + 2 * i : 0x70B + 2 * i], 'little'):04X}"
        for i in range(19)
    ]
    diag, info = describe(args.diagnostic)
    if info["sha256"] != ARCHIVE_HASHES["ESDI.DGS"]:
        raise ValueError("Unrecognized ESDI.DGS")
    report["diagnostic"] = info
    checks = [(0x5083, "b8061c"), (0x5095, "3c1e7403"), (0x54C6, "b80f1c")]
    report["diagnostic_evidence"] = []
    for offset, expected in checks:
        actual = diag[offset : offset + len(bytes.fromhex(expected))]
        if actual.hex() != expected:
            raise ValueError(f"Unexpected ESDI.DGS at {offset:04X}")
        report["diagnostic_evidence"].append(
            {"offset_hex": f"{offset:04X}", "bytes": actual.hex(" ")}
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(
        f"Verified archive identities, {len(evidence)} firmware sites, BIOS tables and diagnostic call sites: {args.output}"
    )


if __name__ == "__main__":
    main()
