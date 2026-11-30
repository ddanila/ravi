# PC004 remaining bounded storage experiments

The owner requested the remaining useful non-destructive, self-recoverable tests
while the serial BASIC receiver was still running. The fourth diskette, from a
different batch and not independently known-good, remained inserted. No diskette
or HDD media writes, CMOS changes, system reset, or boot attempt were made.

## Floppy: verified positioning across the disk

Added `--position --cylinder 0..79` to the existing read runner. Before reading,
it issues two Recalibrate commands, then Seek, verifies each final ST0/PCN with
Sense Interrupt Status, and waits conservatively for settling. Two recalibrations
cover the Intel 8272's 77-step limit from an unknown position. The second must
report normal seek completion and PCN zero. The selected-cylinder seek must
report the requested PCN. No read occurs after an unconfirmed seek.

After each read, including the reset/error path, it starts the motor as needed,
recalibrates twice again, records restoration status, stops the motors, and
returns to BASIC. `restore_failed` is separate from the media result: callers
must stop a sequence if restoration fails. A fresh serial `OK` is required after
every operation. All live positioning and restoration checks passed (`20 xx`,
then `20 00`), final FDC MSR was 80h, and both motor bits were clear.

| Cylinder | Side 0 Read ID | Side 1 Read ID | Side 1 sector 1 |
| --- | --- | --- | --- |
| 0, recalibrated | Missing address mark | Previously valid on this disk | Previously read other sectors |
| 1 | Missing address mark | C1/H1/R1/N2 | 512 bytes, no data CRC/overrun error |
| 40 | Missing address mark | C40/H1/R1/N2 | 512 bytes, no data CRC/overrun error |
| 79 | Missing address mark | C79/H1/R1/N2 | 512 bytes, no data CRC/overrun error |

Read Data results were `44 80 00 C 01 01 02`: the pre-existing single-sector
PIO reader uses EOT rather than a terminal-count pulse, so this is end-of-track
abnormal termination with a full, otherwise error-free sector, not normal TC
completion. Read ID tests have no data-transfer/TC dependency. Head-0 CHRN bytes
on error are not valid recovered sector IDs.

This excludes a failure limited to track zero and demonstrates successful
stepping, track-zero sensing, and usable side-1 reads at representative positions.
It strengthens the case for a side-0 read-path problem, but does not distinguish
head contamination/damage, loading/contact, cable connections, electronics, or
media condition. It is not a full surface scan or alignment calibration.

Cylinders 1 and 40 returned distinct, nonzero data; cylinder 79 returned 512 F6h
bytes already present on the diskette. No files were identified from those
additional sectors, and this diskette was never formatted by this session.

Raw captures are in the sibling `floppy-position-c*-h*` directories; the
[aggregate](floppy-summary.json) records their status and return checks.

Positioning follows the IBM Common Interfaces Diskette chapter (Seek,
Recalibrate, Sense Interrupt Status and timing) and the Intel 8272A specification:

- [IBM Common Interfaces](https://www.ardent-tool.com/docs/pdf/84F9735_PS2_Hardware_Interface_Technical_Reference_Common_Interfaces_Oct90.pdf)
- [Intel 8272A](https://www.threedee.com/jcm/terak/docs/Intel%208272A%20Floppy%20Controller.pdf)

## ESDI: adapter buffer, independent of the drive

The IBM BIOS extension's AH=0Eh handler at 06E4h issues `06F1 0001` for Read
Buffer; AH=0Fh at 06F1h issues `06F0 0001` for Write Buffer. The microcode's
command 11h/10h handlers at 2298h/228Eh transfer adapter RAM through the host
interface. These commands do not read or write disk media. BIOS DMA modes are
4Ch (write host memory) and 44h (read host memory), respectively.

The initial readiness-only probe returned EBh (adapter data-transfer-ready).
Without a supplied DMA transfer, it subsequently reported EC with
`07F1 0C00 00F0 0000 0000 0000 0000`; BSR remained 32h, so the conservative EOI
wait refused to acknowledge it. This was not treated as a clean diagnostic pass.
A bounded adapter hardware reset, permitted while Busy but only with DMA off,
cleared the stall and returned EA/0100. POS 14/27 and BASIC `OK` were restored.
The host did not reset the computer. See the sibling `esdi-buffer-readiness` and
`esdi-buffer-cleanup-reset` captures.

The DMA variant requires the exact disabled slot-8 DDFF configuration and all
other installed adapters disabled. It waits for adapter-specific EBh before
programming channel 5. It saves/restores the 24-bit address, 16-bit count and
extended mode, leaves the channel masked, and leaves its I/O address and all
other channels untouched. It sets exactly 256 word transfers at physical
20000h, using a map-qualified scratch region. Adapter DMA is disabled before
cleanup, including timeout, and no interrupt/PIC/IVT configuration is changed.
The mask is deliberately left set; its original value is not read back by this
interface. This unused channel belongs to the adapter that is again disabled
on return, so BASIC remains usable; this is not an exact restoration of every
volatile DMA bit.

Scratch preparation is separately bounded to 20000h..201FFh. Read operations
prefill scratch with the opposite pattern to avoid an unchanged-buffer false
pass. Results are accepted only with EBh readiness, E1h successful completion,
terminal count FFFFh, restored POS, and a fresh BASIC `OK`. Actual byte-pattern
comparison is performed on the saved candidate, separately from transport
success. Failed candidates must not be interpreted as data recovered from disk.

DMA programming follows IBM Common Interfaces, Direct Memory Access Controller
(Type 1), printed pp. 3–11, and the byte-for-byte BIOS sequence at 08EEh–093Fh.
Adapter BCR bit 1 enables DMA; the status/attention protocol follows the
[IBM ESDI Technical Reference](https://www.ardent-tool.com/docs/pdf/ibm_esdi_trm.pdf).


### Live DMA pattern results

The original 512-byte buffer was read successfully. Two different word sequences
(`A500h..A5FFh` and `5A00h..5AFFh`, little-endian) were each written and read back
with **zero mismatches in all 512 bytes**. The original saved contents were then
written back and read again, also with **zero mismatches**. Every transfer
reported EBh readiness, E1h successful completion, and DMA count FFFFh. All POS
restorations and BASIC return probes passed. The saved DMA address/count/mode
was identical on every call: `AA AA 5C AA AA 40`, independently showing that each
call restored those programmed registers before the next call.

Original and restored SHA-256:
`954adf4b627fe14f6738e1a9d42d6545b3b45792d3c85af9e6f9646680019830`.

The [buffer summary](buffer-summary.json) links the individual captures and
records pattern comparisons. This verifies a 512-byte adapter-buffer window,
DMA in both directions, and the tested data/address patterns. It is not a test
of every byte of adapter SRAM, every DMA channel, or the ESDI electrical link.
Successful host-buffer transfers cannot supply a missing drive Command Complete
signal or validate the drive's internal configuration.

### Validation

`python -m unittest discover -s tests -p 'test_ps2*.py'` passed all **108 tests**
in 29.834 seconds using the local Unicorn verification environment. Ruff checks
and formatting were also applied to the changed Python files. Tests include
bounded seek/return failure paths, CPU register/flag preservation, restricted
scratch writes, DMA direction/address/count, DMA timeout cleanup, rejection
without DMA, and saved-buffer restoration copying. The live captures provide
hardware evidence separately from these simulated-controller tests.


### Final drive check and session state

After the successful buffer tests, Get Device Configuration still failed for
drive 0 with ISR 0Ch and `0709 0C00 1A16 0D40 0000 0000 0000`: error 16h,
invalid cached drive configuration. The fresh device-status query returned
`0908 0000 1A16 0000 0000 0000 0000 0000 0000`. Ready and Selected remain set;
Command Complete remains clear. The low error byte is cached status and the
track-zero bit is emulated by firmware, not evidence of a new physical seek.
No drive geometry or HDD sector was recovered. Drive 1 remained not ready.
See `esdi-after-buffer-config` and `esdi-after-buffer-drive-status` captures.

Thus the tested adapter RAM/host DMA path works while the drive-interface
initialization prerequisite still fails. These tests do not isolate whether
that prerequisite fails in the drive, cables/connectors, power, or the adapter's
ESDI-facing circuitry. Physical inspection and, if available, substitution with
known-good components are now the useful discriminators; more copies of the
same rejected read/configuration commands do not add useful evidence.

The floppy was left at track zero with motors off. The ESDI adapter was restored
to its original disabled POS 14h/27h with DMA disabled; its saved buffer was
verified restored before the final status queries. The final status call returned
a fresh `OK` from BASIC. The existing serial receiver remains usable without
retyping. No disk media was written during this follow-up.

A subsequent [16 KiB buffer test](../pc004-2026-11-30-esdi-buffer-full/README.md)
expanded the original 512-byte coverage to IBM's full diagnostic range. All nine
patterns passed, and the original buffer was restored and verified.
