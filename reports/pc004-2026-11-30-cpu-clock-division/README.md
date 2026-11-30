# PC004 CPU speed: consistent with nominal 16 MHz

**The software measurements strongly support a nominal 16 MHz operating clock.**
They do not support reading the photographed Intel A80386-20 rating as its
actual 20 MHz operating frequency. This is an instruction-timing estimate,
not a direct oscillator measurement.

| Instruction stream | Three elapsed tick counts | Timing-model estimate |
| --- | --- | --- |
| DIV r16 | 55, 55, 55 | 15.41 MHz |
| DIV r32 | 94, 94, 94 | 15.53 MHz |
| AAM, preceding run | 62, 62, 62 | 15.83 MHz |

The estimates include instruction-fetch/memory delays and normal interrupt
servicing; their precision should not be mistaken for accuracy. BIOS timer
quantization also contributes uncertainty. This range is consistent with a
16 MHz machine and with the 8580-071 nominal specification recorded in the
inventory. We have not independently measured its oscillator electrically.

The initial AAD stream gave an incompatible approximately 20.25 MHz estimate
using its published timing. Its cause remains unestablished; that model is
excluded rather than averaged into the other results. See the
[initial run](../pc004-2026-11-30-cpu-clock/README.md).

## Division cross-check

Each stream executes 65,535 iterations of 32 register-only unsigned divisions,
with dividend=1, divisor=1 and remainder=0. The operands remain valid on every
iteration. The streams alternate three times. Intel's
[386 DIV timing](https://www.ardent-tool.com/CPU/docs/Intel/386/manuals/prref386/DIV.htm)
gives 22 clocks for register DIV r16 and 38 for register DIV r32.
[LOOP](https://www.ardent-tool.com/CPU/docs/Intel/386/manuals/prref386/LOOP.htm)
is modeled as 11+m, with m=2 for `F7 F6` and m=3 for `66 F7 F6`.
Nominal totals are 46,988,595 and 80,608,050 cycles respectively.

The BIOS timer method, quantization treatment and assumptions are documented in
the initial report. Both streams agree within one percent in their estimated
rate. An independent direct clock measurement would be required for an exact
MHz figure or to fully calibrate these instruction timings.

## Return and reproducibility

All six samples completed. Every payload was followed by a fresh BASIC `OK`
probe; the final memory-map guard passed and the entire interrupt-vector table
was unchanged. There were no timer/PIC/IVT/FPU/disk/adapter configuration writes.
The bounded loops preserve registers and flags. No retyping is needed.

[Decoded results](result.json) and the raw payloads/packets are retained here.
The full PS/2 automated suite passed **131 tests**, including both timing
streams, complete CPU-register preservation, memory-write boundaries, disabled
interrupts, stopped timer, midnight wrap and refusal to combine disagreeing
clock estimates. Emulation validates implementation, not physical clock timing.

```
python3 tools/ps2_basic/run_cpu_clock.py --division \
  --port /dev/cu.usbserial-2110 --output reports/NEW-UNIQUE-DIRECTORY
```

A subsequent [ULSI FSQRT differential measurement](../pc004-2026-11-30-fpu-clock/README.md)
returned approximately 16.17 MHz in all three pairs. IBM specifies synchronous
CPU/NPX clocks on this Model 80, so this independently exercises the coprocessor
execution engine and supports the nominal 16 MHz conclusion. It uses the same
BIOS time reference and remains an instruction-timing estimate.
