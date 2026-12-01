"""PC004: save, pattern-test and restore IBM's 16 KiB ESDI adapter-buffer range.

Never issues disk read/write commands. Requires the existing serial BASIC runner.
Backup: physical 24000..27FFF; DMA/pattern scratch: 20000..23FFF.
"""

import argparse
import hashlib
import json
import os
import struct
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import send
from run_regions import receive, validate_map

SIZE = 16384
PATTERNS = [
    ("zero", 1, 0),
    ("aa55", 1, 0xAA55),
    ("55aa", 1, 0x55AA),
    ("ff00", 1, 0xFF00),
    ("00ff", 1, 0x00FF),
    ("ones", 1, 0xFFFF),
    ("byte-cycle", 4, 0),
    ("word-address", 2, 0),
    ("inverse-word-address", 3, 0),
]


def pattern_bytes(mode, value):
    if mode == 4:
        return bytes(i % 255 + 1 for i in range(SIZE))
    return b"".join(
        struct.pack("<H", i if mode == 2 else 0xFFFF - i if mode == 3 else value)
        for i in range(SIZE // 2)
    )


def transfer_ok(data):
    return (
        len(data) >= 202
        and data[:4] == b"ESI1"
        and data[6] == 0
        and data[71] in (0, 1)
        and data[111] == 5
        and data[113] == 0xEB
        and data[151] == 0
        and data[153] == 0xE1
        and data[191:194] == b"\x14\x27\0"
        and data[200:202] == b"\xff\xff"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    parser.add_argument("--backend", choices=("basic", "monitor"), default="basic")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    report = {
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "size": SIZE,
        "success": False,
        "original_restored": False,
        "operations": [],
        "patterns": [],
    }
    report["backend"] = args.backend
    source = Path(__file__).parent
    fd = os.open(args.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    synchronized = True
    modified = False
    backed_up = False
    original = None
    dma_state = None
    with tempfile.TemporaryDirectory() as temporary:
        binary = Path(temporary) / "payload.bin"

        def save_report():
            (args.output / "result.json").write_text(
                json.dumps(report, indent=2) + "\n"
            )

        def build(name, **defines):
            subprocess.run(
                send.assembler(args.backend)
                + [
                    *[f"-D{k}={v}" for k, v in defines.items()],
                    str(source / name),
                    "-o",
                    str(binary),
                ],
                check=True,
            )
            return binary.read_bytes()

        def exchange(label, payload, length, timeout=180):
            nonlocal synchronized
            (args.output / f"{label}.payload.bin").write_bytes(payload)
            synchronized = False
            send.transfer(fd, payload, execute=True)
            data = receive(fd, length=length, timeout=timeout)
            (args.output / f"{label}.response.bin").write_bytes(data)
            send.transfer(fd, build("probe.asm"), execute=True)
            if receive(fd) != b"OK\r\n":
                raise RuntimeError(f"{label}: BASIC return probe failed")
            synchronized = True
            report["operations"].append(
                {
                    "label": label,
                    "bytes": len(data),
                    "payload_sha256": hashlib.sha256(payload).hexdigest(),
                    "return_probe": "OK",
                }
            )
            save_report()
            return data

        def prepare(label, mode, value):
            data = exchange(
                label,
                build(
                    "buffer_prepare.asm",
                    BUFFER_BLOCKS=32,
                    PATTERN_MODE=mode,
                    PATTERN=value,
                ),
                6,
            )
            if data != b"PREP\r\n":
                raise RuntimeError(f"{label}: invalid preparation response")

        def copy(label, saving):
            data = exchange(label, build("buffer_copy.asm", SAVE=int(saving)), 6)
            if data != b"BCP1" + bytes([saving, 0]):
                raise RuntimeError(f"{label}: snapshot copy verification failed")

        def transfer(label, writing=False):
            nonlocal dma_state
            data = exchange(
                label,
                build(
                    "esdi_info.asm",
                    QUERY=1,
                    READ_PROBE=3,
                    BUFFER_DMA=2 if writing else 1,
                    BUFFER_BLOCKS=32,
                    BUFFER_OUTPUT=int(not writing),
                ),
                202 if writing else 202 + SIZE,
            )
            operation = report["operations"][-1]
            operation.update(
                transfer_success=transfer_ok(data),
                dma_saved=data[194:200].hex(" "),
                dma_final_count=data[200:202].hex(" "),
                ready_isr=data[113],
                completion_isr=data[153],
            )
            save_report()
            if not transfer_ok(data):
                raise RuntimeError(
                    f"{label}: adapter transfer did not complete successfully"
                )
            if dma_state is not None and data[194:200] != dma_state:
                raise RuntimeError(
                    f"{label}: saved DMA registers changed between calls"
                )
            dma_state = data[194:200]
            return data[202:]

        def restore():
            copy("restore-copy", False)
            transfer("restore-write", True)
            prepare("restore-read-prefill", 1, 0x1234)
            restored = transfer("restore-read")
            (args.output / "restored.bin").write_bytes(restored)
            report["original_restored"] = restored == original
            report["restored_sha256"] = hashlib.sha256(restored).hexdigest()
            save_report()
            if restored != original:
                raise RuntimeError(
                    "Original adapter-buffer restoration mismatch; local original.bin retained"
                )

        try:
            send.configure(fd, args.backend)
            snapshot = exchange("initial-map", build("map.asm"), 1296)
            report["map"] = validate_map(snapshot, backend=args.backend)
            # IBM ESDI.DGS uses byte 7 of the adapter info and table 20,01,02,04,08,10.
            info = exchange(
                "adapter-info", build("esdi_info.asm", QUERY=1, ADAPTER_ONLY=1), 194
            )
            if (
                info[111] != 0
                or info[113] != 0xE1
                or info[115] != 6
                or info[191:194] != b"\x14\x27\0"
            ):
                raise RuntimeError("Adapter information query failed")
            words = info[117:129]
            if words != bytes.fromhex("e9 06 00 00 34 30 30 30 00 00 00 00"):
                raise RuntimeError(
                    "Adapter information differs from qualified PC004 response"
                )
            report["adapter_info"] = words.hex(" ")
            report["ibm_diagnostic_blocks"] = (32, 1, 2, 4, 8, 16)[words[7] - 0x30]
            if report["ibm_diagnostic_blocks"] != 32:
                raise RuntimeError("IBM diagnostic extent is not 16 KiB")
            prepare("original-prefill", 1, 0x1234)
            original = transfer("original-read")
            (args.output / "original.bin").write_bytes(original)
            report["original_sha256"] = hashlib.sha256(original).hexdigest()
            copy("save-backup", True)
            backed_up = True
            save_report()
            print(
                "Saved and verified 16 KiB original buffer; starting patterns",
                flush=True,
            )
            for name, mode, value in PATTERNS:
                expected = pattern_bytes(mode, value)
                prepare(name + "-prepare", mode, value)
                modified = True  # Includes partially completed writes.
                transfer(name + "-write", True)
                # Every expected byte differs from this prefill for constant cases.
                prepare(name + "-prefill", 1, value ^ 0xFFFF)
                actual = transfer(name + "-read")
                (args.output / f"{name}.bin").write_bytes(actual)
                mismatches = [
                    i for i, (a, b) in enumerate(zip(actual, expected)) if a != b
                ]
                result = {
                    "name": name,
                    "mismatches": len(mismatches),
                    "first_mismatch": mismatches[0] if mismatches else None,
                    "sha256": hashlib.sha256(actual).hexdigest(),
                }
                report["patterns"].append(result)
                save_report()
                print(
                    f"{name}: {len(mismatches)} mismatches / {SIZE} bytes", flush=True
                )
                if mismatches:
                    raise RuntimeError(f"{name}: buffer comparison failed")
        except Exception as error:
            report["error"] = str(error)
        finally:
            if modified and backed_up and synchronized:
                try:
                    # Reset only on a failed test; known DMA-off cleanup precedes it.
                    if "error" in report:
                        reset = exchange(
                            "recovery-reset", build("esdi_info.asm", HARD_RESET=1), 194
                        )
                        if reset[111] != 0 or reset[113] != 0xEA:
                            raise RuntimeError("Recovery reset failed")
                    restore()
                    print("Original 16 KiB buffer restored and verified", flush=True)
                except Exception as error:
                    report["restore_error"] = str(error)
            elif modified:
                report["restore_error"] = (
                    "Serial state uncertain; no blind recovery upload. Backup remains at 24000h and in original.bin."
                )
            try:
                if synchronized:
                    final_map = exchange("final-map", build("map.asm"), 1296)
                    validate_map(final_map, backend=args.backend)
            except Exception as error:
                report["final_map_error"] = str(error)
            report["success"] = (
                len(report["patterns"]) == len(PATTERNS)
                and report["original_restored"]
                and not any(k.endswith("error") for k in report)
            )
            report["finished_utc"] = datetime.now(timezone.utc).isoformat()
            save_report()
            try:
                send.finish(fd, report, args.output)
            finally:
                os.close(fd)
    if not report["success"]:
        raise SystemExit(
            f"Buffer test incomplete: {report.get('error', report.get('restore_error', report))}"
        )


if __name__ == "__main__":
    main()
