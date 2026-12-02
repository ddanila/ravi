"""Bounded floppy Read ID or one sector, with map guard and BASIC return probe."""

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
    parser.add_argument("--rate", type=int, choices=(0, 2), default=0)
    parser.add_argument("--head", type=int, choices=(0, 1), default=0)
    parser.add_argument("--read-sector", action="store_true")
    parser.add_argument(
        "--dma-read",
        action="store_true",
        help="PS/2 channel-2 DMA read; restores registers, leaves channel masked",
    )
    parser.add_argument("--sector", type=int, choices=range(1, 19), default=5)
    parser.add_argument("--sectors", type=int, default=1, choices=range(1, 19))
    parser.add_argument("--head-load-ms", type=int, default=16, choices=(16, 254))
    parser.add_argument(
        "--spin-polls", type=int, default=3000000, choices=(300000, 3000000)
    )
    parser.add_argument("--audit-id", action="store_true")
    parser.add_argument("--position", action="store_true")
    parser.add_argument("--cylinder", type=int, choices=range(80), default=0)
    args = parser.parse_args()
    if args.dma_read and (not args.read_sector or not args.position):
        parser.error("--dma-read requires --read-sector --position")
    if args.sector + args.sectors - 1 > 18 or (
        args.sectors != 1 and not args.read_sector
    ):
        parser.error("Multi-sector read must stay within one 18-sector track")
    if args.cylinder and not args.position:
        parser.error("Nonzero cylinder requires --position")
    if args.audit_id and args.read_sector:
        parser.error("Audit is restricted to Read ID")
    args.output.mkdir(parents=True, exist_ok=False)
    report = {"started_utc": datetime.now(timezone.utc).isoformat(), "success": False}
    report["backend"] = args.backend
    source = Path(__file__).parent
    with tempfile.TemporaryDirectory() as directory:
        binary = Path(directory) / "payload.bin"

        def build(name):
            subprocess.run(
                send.assembler(args.backend)
                + [
                    f"-DRATE={args.rate}",
                    f"-DSECTORS={args.sectors}",
                    f"-DHEAD_LOAD={args.head_load_ms}",
                    f"-DSPIN={args.spin_polls}",
                    f"-DPOSITION={int(args.position)}",
                    f"-DCYLINDER={args.cylinder}",
                    f"-DHEAD={args.head}",
                    f"-DAUDIT={int(args.audit_id)}",
                    f"-DREAD_DATA={int(args.read_sector)}",
                    f"-DDMA_TRANSFER={int(args.dma_read)}",
                    f"-DSECTOR={args.sector}",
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
            report["map"] = validate_map(
                snapshot,
                backend=args.backend,
                scratch_regions=((0x20000, 0x20000 + 512 * args.sectors),)
                if args.read_sector
                else (),
            )
            bda = snapshot[16:272]
            report["bda"] = {
                "equipment_word": f"{int.from_bytes(bda[0x10:0x12], 'little'):04X}",
                "floppy_state_3e_42": bda[0x3E:0x43].hex(" "),
                "floppy_state_8b_95": bda[0x8B:0x96].hex(" "),
            }
            payload = build("floppy_id.asm")
            (args.output / "payload.bin").write_bytes(payload)
            report["payload_sha256"] = hashlib.sha256(payload).hexdigest()
            send.transfer(fd, payload, execute=True)
            data = receive(
                fd,
                length=(
                    24 + 512 * args.sectors
                    if args.read_sector
                    else 30
                    if args.audit_id
                    else 22
                )
                + (7 if args.position else 0)
                + (15 if args.dma_read else 0),
                timeout=300 if args.position else 120,
            )
            (args.output / "status.bin").write_bytes(data)
            if data[:4] != (b"FDR1" if args.read_sector else b"FDI1"):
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
            if args.position:
                offset = 24 if args.read_sector else 30 if args.audit_id else 22
                position = data[offset : offset + 7]
                report["position"] = {
                    "requested_cylinder": args.cylinder,
                    "recalibrate_st0_pcn": position[:2].hex(" "),
                    "seek_st0_pcn": position[2:4].hex(" "),
                    "restore_st0_pcn": position[4:6].hex(" "),
                    "restore_failed": position[6],
                }
                data = data[:offset] + data[offset + 7 :]
            if args.dma_read:
                dma = data[24:39]
                report["dma"] = {
                    "before_address_count_mode": dma[:6].hex(" "),
                    "after_address_count_mode": dma[6:12].hex(" "),
                    "remaining_count": int.from_bytes(dma[12:14], "little"),
                    "activated": bool(dma[14]),
                    "registers_restored": dma[:6] == dma[6:12],
                    "exit_channel_masked": bool(dma[14]),
                }
                data = data[:24] + data[39:]
            if args.audit_id:
                report["audit"] = dict(
                    zip(
                        (
                            "st3",
                            "sense_sra",
                            "command_sra",
                            "execution_sra_or",
                            "execution_sra_and",
                            "last_get_msr",
                        ),
                        (f"{v:02X}" for v in data[22:28]),
                    )
                )
                report["audit"]["execution_index_edges"] = int.from_bytes(
                    data[28:30], "little"
                )
            report["id_read_success"] = (
                data[5] == 0
                and data[8] == 7
                and data[9] & 0xC0 == 0
                and data[10:12] == b"\0\0"
            )
            if args.read_sector:
                report["data_count"] = int.from_bytes(data[22:24], "little")
                report["sector"] = args.sector
                report["sectors"] = args.sectors
                report["head_load_ms"] = args.head_load_ms
                report["spin_polls"] = args.spin_polls
                report["sector_read_success"] = (
                    data[5] == 0
                    and data[8] == 7
                    and report["data_count"] == 512 * args.sectors
                    and data[9] & 0xF8 in (0, 0x40)
                    and data[10] & ~0x80 == 0
                    and data[11] == 0
                )
                (args.output / "sector-candidate.bin").write_bytes(data[24:])
                report["sector_sha256"] = hashlib.sha256(data[24:]).hexdigest()
                report["id_read_success"] = None
                if args.dma_read:
                    report["sector_read_success"] = (
                        report["sector_read_success"]
                        and data[9] & 0xC0 == 0
                        and data[10:12] == b"\0\0"
                        and report["dma"]["remaining_count"] == 0xFFFF
                        and report["dma"]["activated"]
                        and report["dma"]["registers_restored"]
                    )
            send.transfer(fd, build("probe.asm"), execute=True)
            response = receive(fd)
            report["return_probe"] = response.decode("ascii", errors="backslashreplace")
            if response != b"OK\r\n":
                raise ValueError("Return probe failed")
            if args.dma_read and not report["dma"]["registers_restored"]:
                raise ValueError(
                    "DMA register restoration mismatch; no automatic retry"
                )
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
