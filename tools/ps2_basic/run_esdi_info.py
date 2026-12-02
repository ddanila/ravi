"""Capture PC004 ESDI pending completion and optionally query device configuration."""

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import send
from esdi_init_profiles import PROFILES, capture_outcome, definitions
from run_regions import receive, validate_map


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    parser.add_argument("--backend", choices=("basic", "monitor"), default="basic")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--query",
        action="store_true",
        help="Query configuration of devices 0 and 1 after acknowledging pending status",
    )
    parser.add_argument(
        "--device-status",
        action="store_true",
        help="Query device status instead of configuration (implies --query)",
    )
    parser.add_argument(
        "--soft-reset",
        action="store_true",
        help="Soft reset and acknowledge completion; separate from queries",
    )
    parser.add_argument(
        "--wait-pending",
        action="store_true",
        help="Wait longer for an outstanding completion",
    )
    parser.add_argument(
        "--read-verify",
        action="store_true",
        help="Read-check one block at RBA zero, without DMA",
    )
    parser.add_argument(
        "--read-probe",
        action="store_true",
        help="Probe Read Data RBA 0; abort if data becomes ready, no DMA",
    )
    parser.add_argument(
        "--header-probe",
        action="store_true",
        help="Probe Get Manufacturing Header; abort at data ready, no DMA",
    )
    parser.add_argument(
        "--adapter",
        action="store_true",
        help="Query controller microcode revision (device 7)",
    )
    parser.add_argument(
        "--seek-zero", action="store_true", help="Seek to RBA zero without media writes"
    )
    parser.add_argument(
        "--translate-zero",
        action="store_true",
        help="Translate RBA zero without media writes",
    )
    parser.add_argument(
        "--hard-reset",
        action="store_true",
        help="Pulse adapter hardware reset with DMA/IRQ disabled",
    )
    parser.add_argument(
        "--adapter-wrap",
        action="store_true",
        help="IBM adapter-only interface wrap diagnostic",
    )
    parser.add_argument(
        "--adapter-diag-status",
        action="store_true",
        help="Read adapter diagnostic status",
    )
    parser.add_argument(
        "--buffer-probe",
        action="store_true",
        help="Read adapter buffer readiness, then abort without DMA",
    )
    parser.add_argument(
        "--buffer-read",
        action="store_true",
        help="Read 512 bytes of volatile adapter RAM via DMA",
    )
    parser.add_argument(
        "--buffer-write",
        action="store_true",
        help="Write a test pattern only to volatile adapter RAM via DMA",
    )
    parser.add_argument(
        "--pattern", type=lambda v: int(v, 0), choices=(0xA500, 0x5A00), default=0xA500
    )
    parser.add_argument(
        "--restore-buffer",
        type=Path,
        help="With --buffer-write, restore a saved 512-byte adapter RAM buffer",
    )
    parser.add_argument(
        "--init-profile",
        choices=tuple(PROFILES),
        help="Prepared initialization experiment; exclusive of operation flags",
    )
    args = parser.parse_args()
    profile_defs = definitions(args.init_profile) if args.init_profile else {}
    if profile_defs.get("ROM_DUMP") and args.backend != "basic":
        parser.error(
            "ROM capture is qualified only for the existing basic/boot-loader ABI"
        )
    if args.init_profile:
        if any(
            (
                args.query,
                args.device_status,
                args.soft_reset,
                args.hard_reset,
                args.wait_pending,
                args.read_verify,
                args.read_probe,
                args.header_probe,
                args.adapter,
                args.seek_zero,
                args.translate_zero,
                args.adapter_wrap,
                args.adapter_diag_status,
                args.buffer_probe,
                args.buffer_read,
                args.buffer_write,
                args.restore_buffer,
            )
        ):
            parser.error("--init-profile cannot be combined with operation flags")
        args.query = bool(profile_defs["QUERY"])
        args.hard_reset = bool(profile_defs.get("HARD_RESET"))
        args.soft_reset = bool(profile_defs.get("SOFT_RESET"))
    if args.restore_buffer and (
        not args.buffer_write or len(args.restore_buffer.read_bytes()) != 512
    ):
        parser.error(
            "Restoring adapter RAM requires --buffer-write and exactly 512 saved bytes"
        )
    buffer_dma = 2 if args.buffer_write else int(args.buffer_read)
    if (
        sum(
            (
                args.soft_reset,
                args.hard_reset,
                args.device_status,
                args.read_verify,
                args.seek_zero,
                args.translate_zero,
                args.read_probe,
                args.header_probe,
                args.buffer_probe,
                args.buffer_read,
                args.buffer_write,
                args.adapter,
                args.adapter_wrap,
                args.adapter_diag_status,
            )
        )
        > 1
    ):
        parser.error("Choose only one controller operation")
    if (args.soft_reset or args.hard_reset) and args.query and not args.init_profile:
        parser.error("Run reset separately from queries")
    if (
        args.device_status
        or args.read_verify
        or args.seek_zero
        or args.translate_zero
        or args.read_probe
        or args.header_probe
        or args.buffer_probe
        or buffer_dma
        or args.adapter
        or args.adapter_wrap
        or args.adapter_diag_status
    ):
        args.query = True
    args.output.mkdir(parents=True, exist_ok=False)
    report = {
        "init_profile": args.init_profile,
        "init_definitions": profile_defs,
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "success": False,
        "query": args.query,
        "device_status": args.device_status,
        "soft_reset": args.soft_reset,
        "hard_reset": args.hard_reset,
        "wait_pending": args.wait_pending,
        "read_verify": args.read_verify,
        "seek_zero": args.seek_zero,
        "translate_zero": args.translate_zero,
        "read_probe": args.read_probe,
        "header_probe": args.header_probe,
        "buffer_probe": args.buffer_probe,
        "buffer_dma": buffer_dma,
        "pattern": args.pattern,
        "restore_buffer": str(args.restore_buffer) if args.restore_buffer else None,
        "adapter": args.adapter,
        "adapter_wrap": args.adapter_wrap,
        "adapter_diag_status": args.adapter_diag_status,
    }
    report["backend"] = args.backend
    source = Path(__file__).parent
    with tempfile.TemporaryDirectory() as directory:
        binary = Path(directory) / "payload.bin"

        def build(name):
            subprocess.run(
                send.assembler(args.backend)
                + [
                    *(
                        [
                            "-DQUERY=1",
                            f"-DBUFFER_DMA={buffer_dma}",
                            f"-DINFO_CMD={18 if args.adapter_wrap else 20 if args.adapter_diag_status else 8 if args.device_status else 9}",
                            f"-DREAD_VERIFY={int(args.read_verify or args.seek_zero or args.translate_zero)}",
                            f"-DNONDATA_CMD={5 if args.seek_zero else 11 if args.translate_zero else 3}",
                            f"-DREAD_PROBE={3 if args.buffer_probe or buffer_dma else 2 if args.header_probe else int(args.read_probe)}",
                            f"-DADAPTER_ONLY={int(args.adapter or args.adapter_wrap or args.adapter_diag_status)}",
                        ]
                        if name == "esdi_info.asm" and args.query
                        else (
                            [
                                f"-DSOFT_RESET={int(args.soft_reset)}",
                                f"-DHARD_RESET={int(args.hard_reset)}",
                            ]
                            if name == "esdi_info.asm"
                            and (args.soft_reset or args.hard_reset)
                            else []
                        )
                    ),
                    *(
                        ["-DWAIT_PENDING=1"]
                        if name == "esdi_info.asm" and args.wait_pending
                        else []
                    ),
                    *(
                        [f"-D{k}={v}" for k, v in profile_defs.items()]
                        if name == "esdi_info.asm"
                        else []
                    ),
                    f"-DPATTERN={args.pattern ^ (0xFF00 if args.buffer_read else 0)}",
                    *(
                        [f'-DRESTORE_BUFFER="{args.restore_buffer.resolve()}"']
                        if args.restore_buffer and name == "buffer_prepare.asm"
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
            # Information commands use only the payload's local data and stack.
            # Keep the original broad scratch guard for adapter-buffer DMA.
            report["map"] = validate_map(
                snapshot,
                backend=args.backend,
                scratch_regions=((0xDC000, 0xE0000),)
                if profile_defs.get("ROM_DUMP")
                else ((0x20000, 0xA0000),)
                if buffer_dma
                else (),
            )
            report["bios_disk_count"] = snapshot[16 + 0x75]
            if buffer_dma:
                send.transfer(fd, build("buffer_prepare.asm"), execute=True)
                if receive(fd) != b"PREP\r\n":
                    raise ValueError("Scratch preparation did not return")
            payload = build("esdi_info.asm")
            (args.output / "payload.bin").write_bytes(payload)
            report["payload_sha256"] = hashlib.sha256(payload).hexdigest()
            send.transfer(fd, payload, execute=True)
            response_started = time.monotonic()
            if profile_defs.get("ROM_DUMP"):
                rom = receive(fd, length=8192, timeout=30)
                (args.output / "rom.bin").write_bytes(rom)
                report["rom"] = {
                    "sha256": hashlib.sha256(rom).hexdigest(),
                    "signature": rom[:3].hex(),
                    "checksum": sum(rom) & 255,
                }
            data = receive(
                fd,
                length=714 if buffer_dma else 194,
                timeout=600
                if profile_defs.get("QUIET_SETTLE")
                else 300
                if profile_defs.get("QUERY_WAIT_MULT")
                else 180,
            )
            report["payload_response_seconds"] = round(
                time.monotonic() - response_started, 3
            )
            (args.output / "info.bin").write_bytes(data)
            if data[:4] != b"ESI1":
                raise ValueError("Invalid POS response")
            report.update(port94=data[4], port96=data[5], status=data[6])
            report["slots"] = [
                {
                    "slot": slot + 1,
                    "id": f"{int.from_bytes(data[7 + slot * 8 : 9 + slot * 8], 'little'):04X}",
                    "pos": data[7 + slot * 8 : 15 + slot * 8].hex(" "),
                }
                for slot in range(8)
            ]
            report["records"] = []
            for offset in (71, 111, 151):
                record = data[offset : offset + 40]
                report["records"].append(
                    {
                        "stage": record[0],
                        "initial_bsr": record[1],
                        "isr": record[2],
                        "pre_eoi_bsr": record[3],
                        "word_count": record[4],
                        "words": [
                            f"{int.from_bytes(record[i : i + 2], 'little'):04X}"
                            for i in range(
                                6, 6 + (record[4] if 1 <= record[4] <= 16 else 0) * 2, 2
                            )
                        ],
                        "eoi": record[38],
                    }
                )
            report["restoration"] = list(data[191:194])
            if buffer_dma:
                report["dma_saved_address_count_mode"] = data[194:200].hex(" ")
                report["dma_final_count"] = data[200:202].hex(" ")
                report["buffer_transfer_success"] = (
                    data[111] == 5
                    and data[113] == 0xEB
                    and data[151] == 0
                    and data[153] == 0xE1
                    and data[200:202] == b"\xff\xff"
                )
                (args.output / "buffer-candidate.bin").write_bytes(data[202:])
                report["buffer_sha256"] = hashlib.sha256(data[202:]).hexdigest()
            print(json.dumps(report, indent=2), flush=True)
            send.transfer(fd, build("probe.asm"), execute=True)
            response = receive(fd)
            report["return_probe"] = response.decode("ascii", errors="backslashreplace")
            if response != b"OK\r\n":
                raise ValueError("Return probe failed")
            report["success"] = (
                data[6] == 0
                and data[191:194] == bytes([0x14, 0x27, 0])
                and data[71] in (0, 1)
                and (not buffer_dma or report["buffer_transfer_success"])
                and (
                    not args.query
                    or (
                        (
                            data[111] == 0
                            or buffer_dma
                            and report["buffer_transfer_success"]
                        )
                        and (
                            args.read_verify
                            or args.seek_zero
                            or args.translate_zero
                            or args.read_probe
                            or args.header_probe
                            or args.buffer_probe
                            or buffer_dma
                            or args.adapter
                            or args.adapter_wrap
                            or args.adapter_diag_status
                            or data[151] == 0
                        )
                    )
                )
                and (not (args.soft_reset or args.hard_reset) or data[111] == 0)
            )
            if args.init_profile:
                report.update(capture_outcome(data, response, args.init_profile))
            print(f"Return probe: {response!r}", flush=True)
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


if __name__ == "__main__":
    main()
