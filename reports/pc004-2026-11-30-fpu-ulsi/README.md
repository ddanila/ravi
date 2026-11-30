# PC004: ULSI US83C87 functional and precision-control test

**The installed coprocessor passed the basic functional tests.** All arithmetic,
eight stack registers and four rounding modes returned the expected values.
The specimen also exhibited the historically reported ULSI precision-control
limitation: it accepted the control bits but continued computing at extended
precision in both reduced-precision modes. This is a measured compatibility
limitation, not evidence of newly failing hardware.

The original 94-byte coprocessor state was restored and saved again with **zero
byte differences**. The post-test control/status were 037Fh/0000h, all interrupt
vectors matched the initial snapshot, and the resident BASIC receiver returned
`OK` after every payload. No disks or adapter settings were touched.

## Exact specimen

The owner's latest downloaded [photo](installed-ulsi.jpg) shows:

- ULSI **Advanced Math Coprocessor DX/DLC**, **US83C87**.
- Markings `10501`, `9401A3A`, copyright 1990.
- No explicit MHz rating is visible. Neither a speed rating nor an exact silicon
  stepping is established from these markings alone.

PC004's inventory entry and photo index were checked, including the fetched
remote version. They did not yet document this chip; their earlier CPU photo
showed the adjacent socket empty. The newer owner photo supplies the installed
part identification. [identification.json](identification.json) records its
source and hash. No edits were made to the inventory repository.

## Results

[Raw captures and decoded results](result.json) retain the uploaded payloads,
CPU/memory snapshots, complete numeric output and original/restored NPX states.

| Test | Observed result |
| --- | --- |
| 7 + 3; 7 − 3; 7 × 3; 21 ÷ 3 | 10; 4; 21; 7 |
| sqrt(2), stored as binary64 | 1.4142135623730951 |
| sin(pi/6), using the 387 FSIN instruction | 0.5 |
| Push eight distinct integers, pop all eight | 88, 77, 66, 55, 44, 33, 22, 11 |
| Convert 2.5: nearest, down, up, truncate | 2, 2, 3, 2 |
| Final numeric status | 0020h: precision/inexact flag only, expected for this workload |
| Full state restore comparison | 94/94 bytes identical |
| Post-test control/status | 037Fh / 0000h |
| Entire interrupt vector table | Unchanged |

### ULSI precision-control behavior

For each selected precision, the test computes `(1 + epsilon) - 1` in x87
registers with round-to-nearest, then stores the result as binary64. The two
exactly representable epsilons are 2^-24 and 2^-53. They expose rounding at the
addition step; merely storing a value to single/double memory would not test
internal precision control.

| Control word / requested mantissa precision | Expected results if honored (epsilon24, epsilon53) | This ULSI |
| --- | --- | --- |
| 007Fh / 24 bits | 0, 0 | 2^-24, 2^-53 |
| 027Fh / 53 bits | 2^-24, 0 | 2^-24, 2^-53 |
| 037Fh / 64 bits | 2^-24, 2^-53 | 2^-24, 2^-53 |

All three control words read back exactly as written. Thus the settings are
stored, but these calculations do not honor the two reduced precision modes.
Norbert Juffa's January 1993 [first-hand coprocessor tests](https://dougx.net/gaming/coproc.html)
reported this behavior in ULSI 83C87 parts. Our run establishes it independently
for this photographed specimen. It is not a unique software identification of
the model or stepping.

## Preservation, watchdog and limits

The test requires the observed real-mode 386 state, EM/TS clear, 387 interface,
BIOS coprocessor-present flag, initialized NPX and an unmasked timer IRQ. It does
not write CR0, PIC masks or PIT registers. The first read-only probe is retained
separately in `../pc004-2026-11-30-fpu-probe/`.

The 1024-byte payload saves CPU registers/flags and the complete 16-bit NPX
state, masks numeric exceptions, runs the tests, then restores the original
state. A temporary IRQ0 handler chains the existing BIOS timer handler and
redirects interrupted test execution after 36 ticks (about two seconds). A
second deadline covers restoration. The original IRQ0 vector is restored before
serial output. The watchdog can recover interruptible coprocessor waits; it
cannot guarantee recovery from a physical bus/CPU lockup that prevents timer
interrupts. No watchdog fired in this run.

Intel's [80387 Programmer's Reference Manual, 1987](https://www.ardent-tool.com/CPU/docs/Intel/387/manuals/231917-001.pdf),
sections 4.8.1, 4.8.5 and 4.8.7, supplies initialization, synchronization and
state-save semantics. Crucially, the status word's bit 15 is not a usable BUSY#
poll on a 387; it mirrors exception-summary status. We use synchronized
instructions and a timer watchdog instead. The manual hash is recorded in
`identification.json`.

Emulator tests exercise arithmetic, precision selection, nonempty original
stack preservation, all CPU registers, memory-write bounds, IRQ0-vector
restoration, first/second watchdog expiry and refusal when EM/TS or timer-mask
conditions are unsuitable. Unicorn updates saved instruction/data pointers for
some control instructions differently from this hardware; emulator state
comparisons exclude those eight pointer bytes. The **live comparison includes
all 94 bytes** and passed.

This is a functional smoke test plus a targeted compatibility check, not an
exhaustive IEEE-754 conformance, thermal, frequency, denormal, exception-delivery
or transcendental-accuracy qualification. Known ULSI differences should not be
misclassified as worn-out hardware.

## Reproduction

```
python3 tools/ps2_basic/run_fpu.py --arithmetic \
  --port /dev/cu.usbserial-2110 --output reports/NEW-UNIQUE-DIRECTORY
```

Omit `--arithmetic` for status/control reads only. Requires the existing PC004
1024-byte BASIC receiver. Do not run concurrent serial clients.

Validation: the complete PS/2 automated suite passed all **124 tests**.
