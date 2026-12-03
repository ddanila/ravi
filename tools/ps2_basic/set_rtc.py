"""Set PC004's clock via BIOS after a qualified current CMOS backup."""

import argparse
import json
import os
import struct
import subprocess
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import cmos_backup
import send
from run_regions import receive


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", required=True)
    p.add_argument("--backup", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    cmos_backup.load(args.backup)
    args.output.mkdir(parents=True, exist_ok=False)
    now = datetime.now(ZoneInfo("Europe/Tallinn")).replace(microsecond=0)

    def bcd(v):
        return (v // 10) * 16 + v % 10

    seconds = now.hour * 3600 + now.minute * 60 + now.second
    defines = dict(
        DATE_CX=bcd(now.year // 100) * 256 + bcd(now.year % 100),
        DATE_DX=bcd(now.month) * 256 + bcd(now.day),
        TIME_CX=bcd(now.hour) * 256 + bcd(now.minute),
        TIME_DX=bcd(now.second) * 256,
        TICKS=seconds * 1573040 // 86400,
    )
    source = Path(__file__).parent
    binary = args.output / "payload.bin"
    subprocess.run(
        [
            "nasm",
            "-f",
            "bin",
            *[f"-D{k}={v}" for k, v in defines.items()],
            str(source / "rtc_set.asm"),
            "-o",
            str(binary),
        ],
        check=True,
    )
    probe = args.output / "probe.bin"
    subprocess.run(
        ["nasm", "-f", "bin", str(source / "probe.asm"), "-o", str(probe)], check=True
    )
    report = {
        "requested_local_time": now.isoformat(),
        "timezone": "Europe/Tallinn",
        "automatic_hardware_dst": False,
        "bios_functions": ["1A/05", "1A/03", "1A/01", "1A/04", "1A/02"],
        "hdd_writes": False,
    }
    fd = os.open(args.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        send.configure(fd)
        send.transfer(fd, binary.read_bytes(), execute=True)
        result = receive(fd, length=16)
        (args.output / "readback.bin").write_bytes(result)
        assert result[:4] == b"RTC1"
        df, dc, dd, tf, tc, td = struct.unpack("<6H", result[4:])
        assert not (df & 1 or tf & 1), "RTC BIOS read failed"

        def unbcd(v):
            assert v & 15 < 10 and v >> 4 < 10
            return (v >> 4) * 10 + (v & 15)

        actual = datetime(
            unbcd(dc >> 8) * 100 + unbcd(dc & 255),
            unbcd(dd >> 8),
            unbcd(dd & 255),
            unbcd(tc >> 8),
            unbcd(tc & 255),
            unbcd(td >> 8),
            tzinfo=now.tzinfo,
        )
        report["readback_local_time"] = actual.isoformat()
        report["host_minus_rtc_seconds"] = (
            datetime.now(now.tzinfo) - actual
        ).total_seconds()
        assert abs(report["host_minus_rtc_seconds"]) < 15, (
            "RTC differs from host by >=15 seconds"
        )
        send.transfer(fd, probe.read_bytes(), execute=True)
        report["return_probe"] = receive(fd, length=4).decode("ascii")
        assert report["return_probe"] == "OK\r\n"
        report["success"] = True
    finally:
        os.close(fd)
        (args.output / "result.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
