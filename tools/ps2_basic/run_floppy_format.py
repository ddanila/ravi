"""Destructive format of one cylinder-zero floppy track, with bounded return."""

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import send
from run_regions import receive, validate_map


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    parser.add_argument("--backend", choices=("basic", "monitor"), default="basic")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--rate", type=int, choices=(0,), default=0)
    parser.add_argument("--head", type=int, choices=(0, 1), default=0)
    parser.add_argument("--format-track", action="store_true", required=True)
    parser.add_argument(
        "--dma", action="store_true", help="Position and format with channel-2 DMA"
    )
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    report = {"started_utc": datetime.now(timezone.utc).isoformat(), "success": False}
    report["backend"] = args.backend
    source = Path(__file__).parent
    with tempfile.TemporaryDirectory() as directory:
        binary = Path(directory) / "payload.bin"

        def build(name):
            if args.dma and name == "floppy_format.asm":
                name = "floppy_id.asm"
            subprocess.run(
                send.assembler(args.backend)
                + [
                    f"-DRATE={args.rate}",
                    f"-DHEAD={args.head}",
                    "-DREAD_DATA=1",
                    *(
                        [
                            "-DDMA_TRANSFER=1",
                            "-DFORMAT_TRACK=1",
                            "-DPOSITION=1",
                            "-DHEAD_LOAD=254",
                            "-DSPIN=300000",
                        ]
                        if args.dma
                        else []
                    ),
                    str(source / name),
                    "-o",
                    str(binary),
                ],
                check=True,
            )
            return binary.read_bytes()

        fd = os.open(args.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            send.configure(fd, args.backend)
            send.transfer(fd, build("map.asm"), execute=True)
            snapshot = receive(fd, length=1296)
            (args.output / "map.bin").write_bytes(snapshot)
            report["map"] = validate_map(snapshot, backend=args.backend)
            bda = snapshot[16:272]
            report["bda"] = {
                "equipment_word": f"{int.from_bytes(bda[0x10:0x12], 'little'):04X}",
                "floppy_state_3e_42": bda[0x3E:0x43].hex(" "),
                "floppy_state_8b_95": bda[0x8B:0x96].hex(" "),
            }
            payload = build("floppy_format.asm")
            (args.output / "payload.bin").write_bytes(payload)
            report["payload_sha256"] = hashlib.sha256(payload).hexdigest()
            send.transfer(fd, payload, execute=True)
            data = receive(
                fd, length=118 if args.dma else 24, timeout=300 if args.dma else 120
            )
            (args.output / "status.bin").write_bytes(data)
            if data[:4] != (b"FDF2" if args.dma else b"FDF1"):
                raise ValueError("Invalid floppy snapshot")
            report.update(
                rate_kbps=500 if data[4] == 0 else 250,
                stage=data[5],
                initial_msr=f"{data[6]:02X}",
                signals=f"{data[7]:02X}",
                result_count=data[8],
                result=data[9:16].hex(" "),
                final_msr=f"{data[16]:02X}",
                final_srb=f"{data[17]:02X}",
            )
            report.update(
                index_edges=int.from_bytes(data[18:20], "little"),
                running_srb=f"{data[20]:02X}",
                head=data[21],
            )
            report["id_bytes_sent"] = int.from_bytes(data[22:24], "little")
            report["format_success"] = (
                data[5] == 0
                and data[8] == 7
                and data[9] & 0xF8 == 0
                and data[10:12] == b"\0\0"
                and report["id_bytes_sent"] == 72
                and data[16] == 0x80
                and data[17] & 3 == 0
            )
            if args.dma:
                report["dma"] = {
                    "before_address_count_mode": data[31:37].hex(" "),
                    "after_address_count_mode": data[37:43].hex(" "),
                    "registers_restored": data[31:37] == data[37:43],
                    "remaining_count": int.from_bytes(data[43:45], "little"),
                    "activated": bool(data[45]),
                }
                report["position_restore_failed"] = data[30]
                expected_ids = bytes(
                    v for r in range(1, 19) for v in (0, args.head, r, 2)
                )
                report["format_success"] &= (
                    report["dma"]["registers_restored"]
                    and data[30] == 0
                    and report["dma"]["remaining_count"] == 65535
                    and report["dma"]["activated"]
                    and data[46:] == expected_ids
                )
            send.transfer(fd, build("probe.asm"), execute=True)
            response = receive(fd)
            report["return_probe"] = response.decode("ascii", errors="backslashreplace")
            if response != b"OK\r\n":
                raise ValueError("Return probe failed")
            if args.dma and (not report["dma"]["registers_restored"] or data[30]):
                raise ValueError("DMA/position restoration failed")
            report["success"] = True
        except Exception as error:
            report["error"] = str(error)
            raise
        finally:
            try:
                send.finish(fd, report, args.output)
            finally:
                os.close(fd)
            report["finished_utc"] = datetime.now(timezone.utc).isoformat()
            (args.output / "result.json").write_text(
                json.dumps(report, indent=2) + "\n"
            )
            print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
