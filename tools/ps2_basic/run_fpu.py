"""Read/test PC004's NPX through the existing BASIC receiver and verify return."""

import argparse
import hashlib
import json
import math
import os
import struct
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import send
from run_regions import receive, validate_map


def decode_probe(data):
    if len(data) != 14 or data[:4] != b"FPU0":
        raise ValueError("Invalid FPU probe response")
    return dict(
        zip(
            ("cr0", "equipment", "status", "control"),
            struct.unpack_from("<IHHH", data, 4),
        )
    )


def decode_test(data):
    if len(data) != 352 or data[:4] != b"FPU1":
        raise ValueError("Invalid FPU arithmetic response")
    values = struct.unpack_from("<6d", data, 14)
    stack = struct.unpack_from("<8i", data, 62)
    rounding = struct.unpack_from("<4i", data, 94)
    control, initial_status, final_status = struct.unpack_from("<3H", data, 8)
    precision = struct.unpack_from("<6d", data, 304)
    ieee = (0, 0, 2**-24, 0, 2**-24, 2**-53)
    extended_only = (2**-24, 2**-53) * 3
    results = dict(
        outcome=data[4],
        completed=bool(data[5]),
        restore_executed=bool(data[6]),
        initial_control=control,
        initial_status=initial_status,
        final_status=final_status,
        arithmetic=dict(
            zip(("7+3", "7-3", "7*3", "21/3", "sqrt(2)", "sin(pi/6)"), values)
        ),
        stack_values=stack,
        rounding_values=rounding,
        precision_control_readback=struct.unpack_from("<3H", data, 298),
        precision_results=precision,
        precision_behavior="24/53/64-bit control honored"
        if precision == ieee
        else "extended precision in every mode (reported ULSI behavior)"
        if precision == extended_only
        else "other; investigate",
        full_state_identical=data[110:204] == data[204:298],
        registers_control_status_tags_identical=data[110:116] == data[204:210]
        and data[124:204] == data[218:298],
        state_differing_offsets=[
            i for i, (a, b) in enumerate(zip(data[110:204], data[204:298])) if a != b
        ],
    )
    results["basic_tests_passed"] = (
        data[4:7] == bytes((0, 1, 1))
        and control == 0x037F
        and initial_status == 0
        and final_status & 0x005F == 0
        and values[:4] == (10, 4, 21, 7)
        and math.isclose(values[4], math.sqrt(2), rel_tol=2e-15)
        and math.isclose(values[5], 0.5, rel_tol=2e-14)
        and stack == (88, 77, 66, 55, 44, 33, 22, 11)
        and rounding == (2, 2, 3, 2)
    )
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--arithmetic", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    report = dict(
        started_utc=datetime.now(timezone.utc).isoformat(), success=False, operations=[]
    )
    source = Path(__file__).parent
    with tempfile.TemporaryDirectory() as directory:
        binary = Path(directory) / "payload.bin"

        def build(name):
            subprocess.run(
                ["nasm", "-f", "bin", str(source / name), "-o", str(binary)], check=True
            )
            return binary.read_bytes()

        def save():
            (args.output / "result.json").write_text(
                json.dumps(report, indent=2) + "\n"
            )

        fd = os.open(args.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)

        def exchange(label, name, length):
            payload = build(name)
            (args.output / f"{label}.payload.bin").write_bytes(payload)
            send.transfer(fd, payload, execute=True)
            data = receive(fd, length=length, timeout=20)
            (args.output / f"{label}.bin").write_bytes(data)
            send.transfer(fd, build("probe.asm"), execute=True)
            if receive(fd) != b"OK\r\n":
                raise ValueError(f"{label}: BASIC return failed")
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
            send.configure(fd)
            before = exchange("initial-map", "map.asm", 1296)
            report["map"] = validate_map(before)
            info = decode_probe(exchange("probe", "fpu_probe.asm", 14))
            report["probe"] = info
            print("Read-only NPX state:", info, flush=True)
            if args.arithmetic:
                # This task is qualified only for the observed initialized 387.
                if (
                    info["cr0"] & 0x1D != 0x10
                    or info["control"] != 0x037F
                    or info["status"] != 0
                    or not info["equipment"] & 2
                ):
                    raise ValueError("NPX state differs from qualified initialized 387")
                raw = exchange("arithmetic", "fpu_test.asm", 352)
                report["test"] = decode_test(raw)
                (args.output / "original-state.bin").write_bytes(raw[110:204])
                (args.output / "restored-state.bin").write_bytes(raw[204:298])
                print(json.dumps(report["test"], indent=2), flush=True)
                report["post_probe"] = decode_probe(
                    exchange("post-probe", "fpu_probe.asm", 14)
                )
            after = exchange("final-map", "map.asm", 1296)
            validate_map(after)
            report["ivt_unchanged"] = before[272:] == after[272:]
            report["success"] = report["ivt_unchanged"] and (
                not args.arithmetic
                or (
                    report["test"]["basic_tests_passed"]
                    and report["test"]["full_state_identical"]
                    and report["post_probe"] == info
                )
            )
            print(
                "Completed; success:",
                report["success"],
                "BASIC receiver ready",
                flush=True,
            )
        except Exception as error:
            report["error"] = str(error)
            raise
        finally:
            os.close(fd)
            report["finished_utc"] = datetime.now(timezone.utc).isoformat()
            save()
    if not report["success"]:
        raise SystemExit("NPX test did not fully pass; inspect result.json")


if __name__ == "__main__":
    main()
