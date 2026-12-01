"""Estimate PC004's 386 clock using documented AAM/AAD cycles and BIOS ticks."""

import argparse
import hashlib
import json
import os
import statistics
import struct
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import send
from run_regions import receive, validate_map

TICK_HZ = (14318180 / 12) / 65536
DAY_TICKS = 0x1800B0


def decode(data):
    if len(data) != 58 or data[:4] not in (b"CPU1", b"CPU2"):
        raise ValueError("Invalid CPU timing packet")
    division = data[:4] == b"CPU2"
    status, completed, loops, unroll = struct.unpack_from("<BBHH", data, 4)
    if status or completed != 6 or loops != 65535 or unroll != (32 if division else 48):
        raise ValueError(
            f"Timing run incomplete or unexpected: {status}, {completed}, {loops}, {unroll}"
        )
    samples = []
    for i in range(6):
        start, end = struct.unpack_from("<II", data, 10 + i * 8)
        ticks = (end - start) % DAY_TICKS
        if not 10 <= ticks <= 300:
            raise ValueError(f"Implausible timing interval: {ticks}")
        instruction = (("DIV16", "DIV32") if division else ("AAM", "AAD"))[i % 2]
        # LOOP is 11+m clocks; next instruction D4/D5 0A has m=2.
        cycles = loops * (
            unroll * ((22, 38) if division else (17, 19))[i % 2]
            + (14 if division and i % 2 else 13)
        )
        low = cycles * TICK_HZ / (ticks + 1) / 1e6
        high = cycles * TICK_HZ / ticks / 1e6
        samples.append(
            dict(
                instruction=instruction,
                start_tick=start,
                end_tick=end,
                elapsed_ticks=ticks,
                nominal_cpu_cycles=cycles,
                estimated_mhz=cycles * TICK_HZ / (ticks + 0.5) / 1e6,
                tick_quantization_mhz_bounds=[low, high],
            )
        )
    first = statistics.median(s["estimated_mhz"] for s in samples[::2])
    second = statistics.median(s["estimated_mhz"] for s in samples[1::2])
    consistent = abs(first - second) / min(first, second) < 0.05
    return dict(
        samples=samples,
        estimated_mhz=statistics.median(s["estimated_mhz"] for s in samples)
        if consistent
        else None,
        first_stream_mhz=first,
        second_stream_mhz=second,
        streams_agree=consistent,
        timer_hz=TICK_HZ,
        caveat="Instruction timing estimate, not direct oscillator measurement. Bounds cover tick quantization only; BIOS interrupts, memory wait states and timer tolerance add systematic uncertainty.",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    parser.add_argument("--backend", choices=("basic", "monitor"), default="basic")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--division", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    source = Path(__file__).parent
    report = dict(
        started_utc=datetime.now(timezone.utc).isoformat(), success=False, operations=[]
    )
    report["backend"] = args.backend
    with tempfile.TemporaryDirectory() as d:
        binary = Path(d) / "payload.bin"

        def build(name):
            subprocess.run(
                send.assembler(args.backend)
                + [
                    *(
                        ["-DDIVISION=1"]
                        if args.division and name == "cpu_clock.asm"
                        else []
                    ),
                    str(source / name),
                    "-o",
                    str(binary),
                ],
                check=True,
            )
            return binary.read_bytes()

        def save():
            (args.output / "result.json").write_text(
                json.dumps(report, indent=2) + "\n"
            )

        fd = os.open(args.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)

        def exchange(label, name, length, timeout=15):
            payload = build(name)
            (args.output / f"{label}.payload.bin").write_bytes(payload)
            send.transfer(fd, payload, execute=True)
            data = receive(fd, length=length, timeout=timeout)
            (args.output / f"{label}.bin").write_bytes(data)
            send.transfer(fd, build("probe.asm"), execute=True)
            if receive(fd) != b"OK\r\n":
                raise ValueError("BASIC return probe failed")
            report["operations"].append(
                dict(
                    label=label,
                    payload_sha256=hashlib.sha256(payload).hexdigest(),
                    return_probe="OK",
                )
            )
            save()
            return data

        try:
            send.configure(fd, args.backend)
            before = exchange("initial-map", "map.asm", 1296)
            report["map"] = validate_map(before, backend=args.backend)
            report["timing"] = decode(
                exchange("timing", "cpu_clock.asm", 58, timeout=90)
            )
            print(json.dumps(report["timing"], indent=2), flush=True)
            after = exchange("final-map", "map.asm", 1296)
            validate_map(after, backend=args.backend)
            report["ivt_unchanged"] = before[272:] == after[272:]
            report["capture_success"] = report["ivt_unchanged"]
            report["success"] = (
                report["capture_success"] and report["timing"]["streams_agree"]
            )
            print("BASIC receiver ready; success:", report["success"], flush=True)
        except Exception as error:
            report["error"] = str(error)
            raise
        finally:
            try:
                send.finish(fd, report, args.output)
            finally:
                os.close(fd)
            report["finished_utc"] = datetime.now(timezone.utc).isoformat()
            save()
    if not report["success"]:
        raise SystemExit("Timing verification failed")


if __name__ == "__main__":
    main()
