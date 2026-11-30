# PC004: ULSI coprocessor clock cross-check

**All three paired measurements gave approximately 16.17 MHz**, supporting the
nominal **16 MHz CPU/coprocessor clock**. The precision of that number does not
imply an electrically measured oscillator frequency.

| Input | Elapsed BIOS ticks, three runs | Final result |
| --- | --- | --- |
| FSQRT repeatedly on 0 | 42, 42, 42 | 0 in every run |
| FSQRT repeatedly on 1 | 166, 166, 166 | 1 in every run |
| Paired difference | 124, 124, 124 | 16.17 MHz from the ULSI timing model |

All six samples completed without watchdog expiry or numeric error. All 94
original/restored state bytes match, the post-probe is back at 037Fh/0000h, the
IVT is unchanged and BASIC is ready. The complete PS/2 suite passed **134 tests**.

The difference is approximately 1% above 16 MHz. Tick quantization alone does
not cover that whole discrepancy; the historical timing table itself reports
approximately one-clock measurement error per instruction, and revision and
interface effects add uncertainty. Treat this as support for nominal 16 MHz,
not as evidence of an exact 16.17 MHz oscillator or overclock.

## Why the coprocessor is a valid cross-check

IBM's [Model 80 Technical Reference, May 1988](https://www.ardent-tool.com/docs/pdf/PS2_Model_80_Technical_Reference_May88.pdf),
pages 1-4 and 3-3, specifies that the math coprocessor operates synchronously
at the system microprocessor's speed. Thus this Model 80 does not normally run
its NPX at a separate frequency.

The installed part was identified from the owner's photo as ULSI US83C87
DX/DLC, markings `10501 / 9401A3A`. Norbert Juffa's January 1993
[first-hand coprocessor report](https://dougx.net/gaming/coproc.html) also states
that the ULSI family lacks the asynchronous numerical-engine clock selection
available on Intel 387 parts. Its 87TIMES measurements, made with a 386DX host,
list FSQRT(0) at 19 clocks and FSQRT(1) at 89 clocks for ULSI 83C87.

## Measurement

The payload executes 32,768 iterations of 48 FSQRT instructions, first on zero
and then on one, alternating for three pairs. Both inputs remain unchanged
under repeated square root; captured final results check that invariant. The
last operation is synchronized before recording the ending BIOS tick.

Each sample starts on a BIOS tick transition. The timing difference between
paired streams corresponds to approximately
`32768 * 48 * (89 - 19) = 110100480` processor clocks. Shared instruction-fetch,
loop and interface overhead largely cancels. Frequency is estimated from that
difference and the normal approximately 18.2065 Hz BIOS tick rate.

This checks the CPU estimate using a different execution engine. It shares the
same BIOS time reference and depends on published ULSI timings matching this
specimen. Instruction overlap, chip revisions, interrupt service and timer
quantization limit accuracy; it is not an independent oscillator measurement.
Reported quantization bounds cover only the one-tick uncertainty in each
paired duration difference, not these systematic uncertainties.

## Preservation

The existing qualified NPX state-save/restore wrapper is reused. All numeric
exceptions are masked during the test, CPU registers/flags are preserved and
the full 94-byte NPX state is restored and compared. A chained BIOS IRQ0
watchdog is rearmed to 240 ticks (about 13.2 seconds) per sample; restoration
retains the separate 36-tick deadline. The initial timer transition also has
a finite polling limit. The IRQ0 vector is restored before serial output.
No PIT/PIC/CR0, disk or adapter settings are changed.

Watchdog behavior, stopped timer, state and register preservation and the
clock decoder have automated tests. Emulation validates implementation and
recovery, not actual coprocessor timing. No software watchdog can recover a
physical bus/CPU failure that prevents timer interrupts.

[Raw packets, payloads and decoded results](result.json) accompany the original
and restored NPX save images. Each operation receives a separate BASIC `OK`
probe, with a final map and IVT comparison.

```
python3 tools/ps2_basic/run_fpu.py --clock \
  --port /dev/cu.usbserial-2110 --output reports/NEW-UNIQUE-DIRECTORY
```
