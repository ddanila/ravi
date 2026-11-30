# PC004 CPU clock estimate: initial AAM/AAD comparison

The resident BASIC receiver runs a finite, register-preserving instruction
benchmark against BIOS timer ticks. [result.json](result.json) contains all six
measurements and the final return/map checks.

## Result

All three AAM samples took 62 ticks (about 15.83 MHz under its documented cycle
model); all three AAD samples took 54 ticks (about 20.25 MHz under its model).
These estimates disagree and **must not be averaged into a CPU frequency**.
The decoder was corrected to return no combined estimate for inconsistent
streams. Raw captures are unchanged; `capture_success` records preserved return,
whereas `success=false` records the failed timing-model cross-check.

A subsequent [division cross-check](../pc004-2026-11-30-cpu-clock-division/README.md)
supported nominal 16 MHz operation. The cause of the AAD discrepancy was not
established; the quoted cycle count is not a reliable calibration for this
particular stream/specimen. It is not evidence of a changing CPU clock or of a
fault. CPU registers, IVT and return to BASIC passed throughout.

## Method

Three alternating pairs of streams each execute 65,535 iterations of 48 AAM or
48 AAD instructions. Intel documents 17 clocks for
[AAM](https://www.ardent-tool.com/CPU/docs/Intel/386/manuals/prref386/AAM.htm),
19 for [AAD](https://www.ardent-tool.com/CPU/docs/Intel/386/manuals/prref386/AAD.htm),
and 11+m for [LOOP](https://www.ardent-tool.com/CPU/docs/Intel/386/manuals/prref386/LOOP.htm).
Here m=2 for the next two-byte instruction. Nominal totals per sample are
54,328,515 clocks (AAM) and 60,619,875 clocks (AAD).

The relatively slow, short arithmetic instructions give the 386 prefetch unit
time to fetch subsequent instructions. Unrolling reduces sensitivity to branch
and memory timing. These are documented 386 instruction timings, not a timing
model for arbitrary x86 processors.

Each sample starts just after a BIOS tick transition and records the tick
counter immediately after its fixed instruction stream. The decoder uses the
normal PC BIOS rate, 1,193,181.667 / 65,536 = approximately 18.2065 ticks/second.
For an elapsed count of N, it estimates duration at (N+0.5) ticks and reports
frequency limits corresponding to N and N+1 ticks. This is timer-quantization
uncertainty only, not a complete confidence interval. Memory wait states, BIOS
interrupt service time, alignment latency and oscillator tolerance add
systematic uncertainty. The negligible final LOOP/setup difference is not
calibrated out.

IBM's [Common Interfaces Technical Reference](https://www.ardent-tool.com/docs/pdf/84F9735_PS2_Hardware_Interface_Technical_Reference_Common_Interfaces_Oct90.pdf),
System Timers (Type 1), describes the independent approximately 1.193 MHz timer
clock and IRQ0 connection. The benchmark relies on the unchanged normal BIOS
tick configuration; it does not measure or alter the PIT divisor.

## Preservation and validation

No timer, PIC, interrupt-vector, FPU, disk or adapter settings are written.
Interrupts stay enabled. If IRQ0 is masked, IF is clear, or the initial tick
transition fails its finite polling bound, the payload refuses/returns.
All timed loops have fixed iteration counts even if the timer stops mid-test.
CPU registers/flags are restored; all memory writes stay within the payload
and stack. Every upload is followed by a separate BASIC `OK` probe, and the
final memory map and entire IVT are checked.

Automated tests verify preservation and memory boundaries, emitted instruction
streams, rejection with disabled interrupts, bounded return on a stopped clock,
and host decoding for 16/20 MHz including BIOS midnight wrap. Emulation verifies
control flow, not the physical clock count of instructions.

```
python3 tools/ps2_basic/run_cpu_clock.py \
  --port /dev/cu.usbserial-2110 --output reports/NEW-UNIQUE-DIRECTORY
```

Requires PC004's existing 1024-byte ROM BASIC serial receiver. No retyping or
computer reset is involved.
