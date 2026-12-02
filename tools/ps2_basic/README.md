# PC004 ROM BASIC serial bootstrap

Experimental receiver for the IBM PS/2 Model 80 (8580-071). On 2026-11-30,
BIOS reported COM1 at 03F8h and BASIC received decimal 65 from the Mac at
9600 8N1. The receiver then completed two consecutive uploads of probe.asm
through /dev/cu.usbserial-2110. Each upload echoed and verified all 1024 RAM
bytes, received a single G command, and returned exactly `OK\r\n` to the host.
No user intervention occurred between uploads. This qualifies the probe's
execution, return to BASIC, and subsequent reload on PC004. Interrupted-transfer
recovery and arbitrary payloads have not been hardware qualified.

The receiver uses a 1024-byte integer array in BASIC's default data segment.
All scalar variables are created before the array to avoid relocating it when
variables are added. Do not introduce new variables while a transfer is active.
The code is position independent and entered by a BASIC far CALL without
arguments. Payloads must preserve BASIC's registers, stack, segments and flags,
and return with RETF. They cannot assume a DOS environment.

From the existing three-line receive test, press Ctrl+Break. Keep lines 10 and
20; enter lines 5, 15, 30, 40, 50 and 60 from receiver.bas, then RUN.

Build and upload the returning probe:

```sh
nasm -f bin tools/ps2_basic/probe.asm -o build/ps2-basic-probe.bin
python3 tools/ps2_basic/send.py --port /dev/cu.usbserial-2110 \
  --execute build/ps2-basic-probe.bin
```

The host pads the payload to 1024 bytes and waits for each byte to be echoed
from the destination RAM before sending the next. Only after all echoes match
does it send G to execute. Without --execute it sends R to discard the block
and restart reception. There are no automatic retransmissions or execution
retries. This checks byte delivery, not payload safety or immunity to later RAM
corruption. A bad echo or timeout requires Ctrl+Break and RUN to resynchronize.

The probe emits OK followed by CR/LF and returns. Its UART transmit waits are
bounded, so a nonresponsive UART also returns to BASIC. After return, the BASIC
program automatically waits for another full block. Sending the probe twice
checks this return/reload path on hardware.

Ctrl+Break and RUN recover interrupted transfers without retyping. This is
RAM-only: power loss, reset, corrupted BASIC memory, or arbitrary hanging
payloads are not recoverable by this mechanism. No watchdog is installed. Keep
experiments bounded and returning until a persistent boot medium exists.

The sender's tests use a pseudo-terminal to check verified execution, discard,
corrupted echoes, and receive timeouts. The probe is also checked in a 16-bit
CPU emulator for both successful transmission and UART timeout, including the
far return and register/flag preservation. These do not qualify ROM BASIC or
the physical machine.

## Bounded scratch RAM test

`ram512.asm` tests only bytes 512..1023 of the receiver's existing array. The
assembler enforces that code and constant data fit in bytes 0..511. It performs
12 byte-pattern write/read passes (00, FF, AA, 55 and eight walking-one values),
then two word-index passes (index and inverse index), and clears the scratch
area back to the uploaded zeros. Both success and mismatch paths return to
BASIC; serial transmit polling is bounded. It does not disable interrupts or
access other RAM except its ordinary stack frame. It is not a whole-memory,
retention, or comprehensive coupling-fault test, and cannot guarantee recovery
from physical faults affecting the running code or BASIC itself.

```sh
nasm -f bin tools/ps2_basic/ram512.asm -o build/ps2-basic-ram512.bin
python3 tools/ps2_basic/send.py --port /dev/cu.usbserial-2110 \
  --execute build/ps2-basic-ram512.bin
```

On 2026-11-30 PC004 verified the 1024-byte upload and returned exactly
`RAM512 PASS 14\r\n`. A subsequent upload of the original probe verified all
1024 bytes and returned `OK\r\n`, without user intervention. This establishes
the tested scratch region passed and the return/reload path remained working;
it says nothing about the rest of the installed memory.

`tests/test_ps2_ram512.py` uses NASM and optional Unicorn to exercise success,
injected scratch-memory mismatch, and UART timeout. It checks write boundaries,
complete pass coverage, register/flag preservation, scratch cleanup and far
return at a nonzero entry offset. Run alongside sender tests with:

```sh
python3 -m unittest discover -s tests -p 'test_ps2*.py'
```

## Qualified conventional-memory window

`map.asm` reads six entry-state words (CS, DS, ES, SS, SP, payload offset), the
256-byte BIOS data area, and the 1024-byte interrupt vector table. It sends
`MAP1`, the six little-endian words, BDA, then IVT. It writes only its stack
frame and the UART, and has bounded transmit polling. CPU emulation checked its
exact 1296-byte output and register-preserving far return, including UART timeout.

PC004 reported CS=DS=ES=SS=0060h, SP=FFF4h, payload offset 0949h, 639 KiB of
conventional RAM, and EBDA segment 9FC0h. No interrupt vector pointed into
conventional RAM above physical address 00500h. ROM BASIC's 64-KiB workspace
starting at physical 00600h therefore ends below 10600h. We conservatively
preserve everything below 20000h and everything at or above 9C000h. This leaves
a test window of 20000h..9BFFFh (496 KiB), excluding the entire BASIC workspace,
receiver, stack, IVT/BDA, a lower guard region, a 15-KiB upper conventional
guard region, EBDA, video memory, and option/system ROM space.

The BDA word at 40:13h excludes EBDA; 40:0Eh gives its segment on PS/2 systems.
See IBM's [BIOS Interface Technical Reference, April 1987](https://bitsavers.trailing-edge.com/pdf/ibm/pc/ps2/PS2_and_PC_BIOS_Interface_Technical_Reference_Apr87.pdf).
The configuration errors mean these observations are not proof of total fitted
RAM or the configuration of extended memory. Extended memory is not touched.

`region.asm` is deliberately specific to this observed PC004 layout. Assembly
rejects ranges outside the window, calls larger than 32 KiB, and partial
512-byte blocks. Runtime guards require the four entry segments and the BDA
limits above. Each 512-byte block is backed up in the upper half of the existing
BASIC array, tested using the same 14 pattern passes, restored, and compared
against its backup. A mismatch stops further testing after restoration. A
restoration mismatch reports `RESTORE FAIL`; a changed layout reports
`REGION REFUSED` before any target-memory write. Every response path returns to
BASIC, including bounded UART timeout. Physical faults affecting the executing
code or BASIC can still prevent return.

`run_regions.py` first collects a fresh map and checks the segments, BIOS limits,
and interrupt vectors. It then uploads and executes 15 sections of 32 KiB and
one section of 16 KiB, checking each response and stopping on any unexpected
result. A final original `OK` probe checks the return/reload path. Results are
saved incrementally with each payload's SHA-256; there are no automatic retries.
Use a new output directory for each run:

```sh
python3 tools/ps2_basic/run_regions.py --port /dev/cu.usbserial-2110 \
  --output reports/pc004-2026-11-30-conventional
```

Tests cover map rejection, full 32-KiB restoration and write boundaries,
injected memory mismatch, changed BIOS limits, UART timeout, and preservation
of registers/flags and the far return. The test checks each 512-byte block
separately: it does not establish absence of aliases between blocks, long-term
retention, all coupling faults, or correctness of untested/extended memory.

Hardware run on 2026-11-30: all 16 sections returned `REGION PASS\r\n`, covering
507904 bytes (496 KiB). The final probe returned `OK\r\n` without intervention.
The [saved result](../../reports/pc004-2026-11-30-conventional/result.json)
contains range boundaries, payload hashes, responses, and timestamps; the
adjacent `map.bin` preserves the read-only snapshot used for qualification.

## Relocating to test BASIC's low-memory workspace

`relocate.asm` is a PC004-specific 386 real-mode diagnostic that fits the same
1024-byte upload. It reserves these previously tested upper-memory regions:

| Physical range | Purpose |
| --- | --- |
| 20000h..3FFFFh | Primary copy of low 128 KiB |
| 40000h..5FFFFh | Independent second copy |
| 60000h..603FFh | Verified relocated runner and its state |
| 60400h..607FFh | Private copy of the interrupt vector table |
| Below 62000h, within this reserved upper workspace | Separate downward-growing stack |

These are scratch regions outside BASIC's workspace; their prior contents are
replaced by the diagnostic and backups. No RAM above 1 MiB, disks, CMOS settings,
memory mapping, DMA programming, or parity-mask configuration is changed.

The entry saves BASIC's registers, stack pointer and return location, disables
maskable interrupts, copies and verifies the runner, and jumps to it. The upper
runner switches stacks before taking either low-memory snapshot. It accepts a
real-mode IDTR at base zero with limit at least 03FFh and saves the exact original
IDTR. A private upper IVT retains the original vectors except NMI: the temporary
NMI handler records an event in upper memory and returns without using BASIC.
The physical IVT and BDA at 00000h..004FFh are never overwritten.

Both snapshots copy the full low 128 KiB. Every restorable byte (00500h..1FFFFh)
is compared against each snapshot before pattern writes are allowed. The
snapshot copies are compared again before restoration. The pattern test uses
14 passes per 256-byte block. All original contents in the target range are
restored and compared against the selected snapshot before the old IDTR, stack,
registers, flags and BASIC return address are reinstated. A bounded serial
report is emitted from upper memory.

The DMA status-history registers are read and cleared before staging, checked
again before destructive work, and polled between tested blocks. Newly observed
DMA activity prevents testing or stops further patterns and triggers restoration.
These are activity checks, not a bus-master interlock: use only this idle ROM
BASIC bench setup, with no concurrent peripheral transfers. Interrupt masking
can delay or lose timer ticks. The test avoids writes to the Model 80's
asymmetric/write-only NMI and arbitration controls. If its temporary handler
observes an NMI, it restores memory and reports the event; only after restoration
does it read the arbiter to clear the NMI arbitration hold. Repeated NMIs or a
physical failure in executing code/stack still cannot be made recoverable by
software alone.

Hardware behavior comes from IBM's [Model 80 Technical Reference, May 1988](https://www.ardent-tool.com/docs/pdf/PS2_Model_80_Technical_Reference_May88.pdf),
system-board pages 3-13 through 3-15 and 3-48 through 3-50, and its
[Hardware Interface Technical Reference, October 1990](https://www.ardent-tool.com/docs/pdf/84F9735_PS2_Hardware_Interface_Technical_Reference_Common_Interfaces_Oct90.pdf),
DMA chapter pages 6 and 8. In particular, masking port 70h does not mask every
NMI source, and DMA status reads clear the recorded history.

If backup copies disagree or restoration cannot be verified, the runner stays
in its upper-memory recovery loop instead of returning to BASIC. It reports
`LOW BACKUP FAIL: R/S` or `LOW RESTORE FAIL: R/S`. A deliberate serial `R` requests
restoration from the primary snapshot; `S` selects the secondary. Do not send
another 1024-byte upload in this state. Recovery commands are not sent
automatically: the failure must be investigated before choosing a snapshot.

`run_relocation.py` defaults to the non-destructive rehearsal. With
`--test-after-dry`, it requires `LOW DRY PASS`, a separate `OK` probe, and an
unchanged map before uploading the destructive variant. It then requires
`LOW TEST PASS`, another `OK` probe, and an unchanged map. Use a new output
directory for every invocation:

```sh
python3 tools/ps2_basic/run_relocation.py --port /dev/cu.usbserial-2110 \
  --output reports/pc004-2026-11-30-low-relocation-02 --test-after-dry
```

Ten relocation emulator tests cover complete pattern coverage, return-state
preservation, write boundaries, dry relocation, a pattern mismatch, bad initial
copy, disagreeing backups, restoration failure plus explicit recovery, new DMA
activity, an injected NMI through the private IVT, UART timeout and short-IDT
refusal. They verify the original interrupt-table limit is restored exactly.

### PC004 hardware result, 2026-11-30

The first rehearsal safely returned `LOW REFUSED`, followed by a successful
standalone `OK` probe. Read-only inspection identified the original IDTR as base
00000000h, limit FFFFh; the initial guard had required exactly 03FFh. The guard
was corrected to accept limits at least 03FFh, and the emulator tests rerun.
That refused run and its inspection are retained under
`reports/pc004-2026-11-30-low-relocation/`.

The [successful second run](../../reports/pc004-2026-11-30-low-relocation-02/result.json)
returned `LOW DRY PASS`, `OK`, `LOW TEST PASS`, and `OK`. The maps before, after
rehearsal, and after testing agree. Subsequent read-only inspection confirmed
IDTR base zero/limit FFFFh and zero NMI/failure flags in the relocated runner.
`inspect_relocation.asm` emits `RDI1`, six IDTR bytes, port 61h/92h/08h/D0h bytes,
then the 1024-byte upper runner; raw inspection evidence is saved alongside
the result. Inspection itself was emulated before hardware use.

This adds 129792 bytes (126.75 KiB) of tested/restored low memory. Together with
the earlier 496-KiB test, pattern coverage is continuous from 00500h through
9BFFFh: 637696 bytes (622.75 KiB). The first 1.25 KiB, upper 15 KiB of reported
conventional RAM, EBDA, and extended RAM remain outside pattern coverage.
The per-block patterns do not establish absence of aliases between blocks,
retention faults, or every coupling fault.

## ESDI investigation: MCA inventory and status

`run_inventory.py` uses the existing BASIC receiver to capture the memory map,
read all eight slots' POS bytes, and run a return probe. `pos.asm` masks CPU
interrupts only during setup access, refuses unexpected board/adapter setup or
channel-reset state, uses byte I/O, and deselects each slot before serial output.
Default inventory does not write any adapter POS register.

```sh
python3 tools/ps2_basic/run_inventory.py --port /dev/cu.usbserial-2110 \
  --output reports/new-pos-inventory
```

The optional `--esdi-status` is specific to PC004's exact captured inventory.
It refuses any difference in the 64 POS bytes, including another adapter being
enabled. It temporarily changes slot 8 POS3 from 27h to 2Fh (ROM disabled), then
POS2 from 14h to 15h (adapter enabled), samples only Basic Status at 3512h sixteen
times, disables the adapter again, restores POS3, and reads back both bytes.
It issues no controller commands, no CMOS writes, and no disk writes. CPU
interrupts stay masked during this brief operation; all setup access is cleared
before flags are restored. No BIOS ROM entry point is called. Interrupt Status
and the Status Interface FIFO are deliberately left unread at this stage.

The response is `POS1`, initial ports 94h/96h, scan status, and 64 POS bytes;
the status variant appends 16 samples, restored POS2/POS3, and stage status.
Eight emulator tests verify slot selection, setup/reset refusal, exact inventory
qualification, permitted port writes, configuration restoration, register/flag
preservation, and bounded UART failure after cleanup.

### PC004 results, 2026-11-30

[Inventory](../../reports/pc004-2026-11-30-esdi-inventory/result.json) found:

- Slot 1: ID FCFF, POS `FF FC FE FF FE FF FF FF`; enable bit clear.
  Exact adapter identity has not been established here.
- Slots 2–7: all FF (no responding adapter detected).
- Slot 8: IBM ESDI Fixed Disk Drive Adapter/A, ID DDFF,
  POS `FF DD 14 27 FF FF FF FF`. Adapter disabled; primary I/O 3510h–3517h,
  arbitration level 5, fairness enabled; configured ROM DC000h–DFFFFh,
  16-word burst setting. The disabled adapter does not currently map that ROM.
- BIOS hard disk count remains zero. Both setup controls are in normal state
  (94h=FFh, 96h reads70h, whose reserved bits read as ones).

The [temporary status probe](../../reports/pc004-2026-11-30-esdi-status/result.json)
returned 59h in all sixteen samples: interrupt-pending, busy, status-out-full,
and interrupt bits set; DMA-enable, command-in-progress and transfer-request
bits clear. The samples are immediate observations, not evidence of a persistent
hang. The pending completion has not yet been decoded. Original POS2=14h and
POS3=27h were read back after restoration. Both live runs ended with `OK` from a
new payload, confirming return to the BASIC receiver.

This establishes controller identification and register access, not drive health,
capacity, or sector readability. Next work is to decode/acknowledge the pending
controller response with bounded waits and then query device configuration before
attempting a sector read. Avoid blind BIOS calls while the disk BIOS is absent.

Register meanings and command protocol are from IBM's
[ESDI Fixed Disk Drive Adapter/A Technical Reference, April 1987](https://www.ardent-tool.com/docs/pdf/ibm_esdi_trm.pdf),
printed pages 9–20. Setup selection follows the
[Model 80 Technical Reference](https://www.ardent-tool.com/docs/pdf/PS2_Model_80_Technical_Reference_May88.pdf),
printed pages 2-3, 2-4, 2-7, and 2-12. IBM warns against resource conflicts when
changing POS settings; the status probe keeps ROM disabled and requires the
known inventory in which every detected adapter is disabled.

## ESDI completion and information commands

`run_esdi_info.py` / `esdi_info.asm` extend the qualified POS guard with bounded,
polled controller status handling. The default captures and acknowledges an
existing completion. `--query` adds Get Device Configuration for devices 0/1;
`--device-status` uses Get Device Status instead. The default information-query mode permits only
opcodes 0608h/0609h (plus device-select bits), followed by a zero reserved word.
Additional reset and read-probe modes are described below. No mode enables DMA
or issues a media write or format command. Original POS2/POS3 and all general registers, segments,
and flags are restored before UART output. CPU interrupts remain masked during
controller access; long error waits can lose timer ticks in this bench setup.

```sh
python3 tools/ps2_basic/run_esdi_info.py --port /dev/cu.usbserial-2110 \
  --output reports/new-esdi-completion
python3 tools/ps2_basic/run_esdi_info.py --port /dev/cu.usbserial-2110 \
  --output reports/new-esdi-configuration --query
python3 tools/ps2_basic/run_esdi_info.py --port /dev/cu.usbserial-2110 \
  --output reports/new-esdi-device-status --device-status
```

Response `ESI1` contains the same 71-byte inventory prefix, then three 40-byte
records (existing completion, device 0, device 1), and three restoration bytes.
Each record has stage, initial Basic Status, interrupt status, pre-EOI Basic
Status, number of captured words, device scratch byte, up to 16 little-endian
status words, EOI byte, and one reserved byte. FF-filled records/fields are
unvisited. Stages: 0 completed; 1 no existing interrupt; 2 controller-ready
wait expired; 3 command-word wait expired; 4 completion wait expired;
5 unexpected data-transfer-ready or attention-error; 6 invalid status count;
7 status-word/EOI-ready wait expired. Counts outside 1..16 are not decoded as
words. Older initial reports show FF padding as words for unvisited records;
the raw files remain authoritative. A report's `success` means the transaction
and return completed, **not** that the drive command succeeded: examine ISR
and returned error fields separately.

Ordinary handshakes are bounded at one million status polls. Later reset and
completion modes use the larger finite budgets described below. Status blocks are limited to
16 words. Data-transfer-ready and attention-error responses are never sent EOI.
Reset completion is special: IBM's printed page 47 says Busy remains set until
EOI, so reset acknowledgment waits only for interrupt-pending to clear. Other
completions wait for both Busy and interrupt-pending to clear. A timeout stops
further queries and disables the adapter; it does not claim to cancel an
outstanding controller operation. A later run must inspect pending state again.

Ten emulator tests cover reset acknowledgment, both information opcodes,
inventory mismatch, missing status words, malformed count, unexpected transfer
request, stalled command acceptance/completion, UART timeout, and restoration
of configuration and CPU state. The pending completion was qualified on hardware
before queries were sent.

### PC004 information results, 2026-11-30

- [Pending completion](../../reports/pc004-2026-11-30-esdi-completion/result.json):
  ISR EAh (adapter reset complete), one status word 0100h (no self-test error).
  Busy was still set before EOI E2h, exactly as documented. The next run found
  Basic Status zero with no pending interrupt.
- [Configuration queries](../../reports/pc004-2026-11-30-esdi-configuration/result.json):
  device 0 ISR 0Ch, words `0709 0C00 1816 0141 0000 0000 C3C4`;
  device 1 ISR 2Ch, words `0729 0C00 0110 0141 0000 0000 C3C4`.
  Both are failure status blocks, not geometry. Device 0 status 18h says ready
  and selected; error 16h is **No Device Configuration Information (Error Reading
  Information)**. Device 1 error 10h is **Device Not Ready**, consistent with no
  second drive but not by itself proof of physical absence. Other failure-block
  fields are preserved without interpreting them as valid geometry or capacity.
- [Detailed device status](../../reports/pc004-2026-11-30-esdi-device-status/result.json):
  both status queries completed successfully (ISR 01h/21h, nine-word blocks).
  Device 0 retained status/error 1816h; device 1 retained 0110h. Interface error
  bits and standard/vendor status words were all zero, adding no more specific
  cause for the configuration-read failure.

All three runs restored POS2=14h, POS3=27h and ended with a fresh `OK` probe.
No sector data has been read, and no disk contents or CMOS settings were written.
Controller self-test passes, but usable disk geometry is still unavailable. The
results do not distinguish unreadable drive metadata, incompatible disk format,
or a lower-level drive/interface problem. A bounded documented soft reset and
configuration retry is a possible next diagnostic step; neither was performed
in these runs. Further media-reading work must account for this failure rather
than treating the seven-word error response as a successful six-word geometry
response. Protocol/error definitions: IBM ESDI reference, printed pages 19–23,
35–38, and 44–47.

### Continuing toward reads without repeated confirmations

The owner authorized continuing non-destructive, recoverable controller tests
without approval at each step. The next live sequence tested a soft reset, a
configuration retry, completion recovery, Read Verify, Read Data, Get
Manufacturing Header, and adapter revision. All executed payloads returned to
BASIC and passed a separate `OK` probe. No reset of the PS/2 itself was performed.

New mutually exclusive operations in `run_esdi_info.py` (always use a fresh
`--output` directory and the same `--port` as above):

- `--soft-reset`: send adapter Attention E4h only when idle, wait up to five
  million polls for reset completion, capture/acknowledge it, then restore POS.
  This invokes the adapter's documented recalibration/configuration-read path.
  It runs separately from drive queries because reset completion can precede
  completion of drive recalibration.
- `--wait-pending`: wait up to twenty million polls for a command already in
  progress, then capture/acknowledge its completion. Does not issue a new command.
- `--read-verify`: four command words `4603 0001 0000 0000`, testing one block
  at RBA zero without a DMA transfer. IBM specifies that this command disables
  normal read retries and ECC correction, so a failed Verify alone is not proof
  that an ordinary Read would fail.
- `--read-probe`: `4201 0001 0000 0000`, an ordinary one-block Read Data request
  for RBA zero. DMA remains disabled. If the controller reaches Data Transfer
  Ready (ISR 0Bh), the probe records it without EOI, waits boundedly for command
  completion, and sends Abort (03h) if still waiting. Abort completion is captured
  and acknowledged in the third record. Thus this mode probes the read path;
  it does **not** retrieve sector bytes.
- `--header-probe`: `0615 0001`, Get Manufacturing Header, with the same
  no-DMA/data-ready/abort handling as Read Data.
- `--adapter`: Get Device Configuration for device 7, to read microcode revision.

Query completion waits now allow twenty million polls; command-word handshakes
remain one million. Abort completion allows five million. The host response
budget is 45 seconds. These are finite instruction budgets, not calibrated wall
clock timers. CPU interrupts are masked while the adapter is enabled; stalled
operations can therefore delay/lose timer ticks. Timeouts restore POS and return
but may leave an internal command pending. They must not be interpreted as a
successful cancellation. The explicit delayed-completion path handles that case.

Nineteen emulator tests now include the exact reset/verify/read/header/adapter
command streams, longer pending waits, successful abort after data-ready, and
abort timeout. Every modeled output port is checked; no DMA programming, Basic
Control writes, media-write opcode, or format opcode is permitted. Tests shorten
poll budgets to exercise timeout branches; hardware builds retain the full
budgets. The data-ready/abort branch passed emulation but has not been exercised
on PC004: all media requests failed before reaching data-ready.

#### Live results

| Operation | Capture directory under `reports/` | Result |
| --- | --- | --- |
| Soft reset | `pc004-2026-11-30-esdi-soft-reset` | ISR EAh, status 0100h, no self-test error; POS restored and `OK` |
| Configuration retry | `pc004-2026-11-30-esdi-configuration-after-reset` | Short completion wait expired; remaining queries skipped; POS restored and `OK` |
| Pending snapshot | `pc004-2026-11-30-esdi-late-configuration` | BSR 20h: query still in progress; no new command; `OK` |
| Longer pending wait | `pc004-2026-11-30-esdi-wait-configuration` | Captured failure for prior Get Configuration: `0709 0C00 1A16 000A 0000 0000 0000`; EOI, restore, `OK` |
| Read Verify, RBA 0 | `pc004-2026-11-30-esdi-read-verify` | ISR 0Ch; `0703 0C00 1A16 000A 0000 0000 0000`; restore, `OK` |
| Ordinary Read Data, RBA 0 | `pc004-2026-11-30-esdi-read-data-probe` | ISR 0Ch; `0701 0C00 1A16 000A 0000 0000 0000`; never data-ready; restore, `OK` |
| Manufacturing-header read | `pc004-2026-11-30-esdi-manufacturing-header-probe` | ISR 0Ch; `0715 0C00 1A16 000A 0000 0000 0000`; never data-ready; restore, `OK` |
| Adapter configuration | `pc004-2026-11-30-esdi-adapter-revision` | ISR E1h success; `06E9 0000 3034 3030 0000 0000`; revision field 30303034h, ASCII `0004`; restore, `OK` |

The repeated drive error is 16h, **No Device Configuration Information (Error
Reading Information)**. Status 1Ah reports ready, selected, and track zero.
The remaining error-block words are recorded verbatim; they are not successful
geometry or sector counts. In particular, do not interpret the returned 000Ah as
proof of ten requested blocks: each read probe sent a block count of one.

This establishes a live controller command path and a stable failure before any
sector DMA request. The original disabled MCA configuration was one obstacle;
restoring controller access alone does not solve the drive-information failure.
It does not establish whether the cause is cabling, drive/interface electronics,
incompatible configuration/format, or unreadable drive information. No sector
bytes have been recovered and nothing was written to the disk or CMOS.

The inventory HDD photo `PXL_20261126_120332854.jpg` shows a barcode
`B1AC3175810`, but no unambiguous model/capacity label. Other inspected nearby
photos show the motherboard and battery, not the missing drive label. The owner
has been asked for non-invasive spin/seek observations and a readable model
label to guide hardware-specific investigation. Do not suggest a low-level format
as a way to preserve/recover the existing contents, and do not change live drive
cables. A hardware power cycle would also lose the resident BASIC receiver.

Sources: IBM ESDI reference printed pages 14–15, 19–20, 24–25, 37–38, 41–42,
45–47. Page 14 explicitly says reset rereads device configuration and may signal
completion before drive recalibration finishes.

### Confirmed drive identification and post-read status

The drive is **IBM 90X8528, Type 0667**, confirmed by the owner on
2026-12-01. This supersedes the earlier tentative identification and request
for a model label. They may hear the spindle spinning, but are
not certain; there are definitely no repetitive clicks reported.

A further [detailed-status capture](../../reports/pc004-2026-11-30-esdi-status-after-read-attempts/result.json)
after recalibration and the read attempts returned successful Get Device Status
commands. Device 0 returned `0908 0000 1A16 0000 0000 0000 0000 0000 0000`:
the same configuration-information error, with ready/selected/track-zero bits
and no additional interface-error bits or standard/vendor status. Device 1
returned `0928 0000 0100 0000 0000 0000 0000 0000 0000`; ready remains clear,
but its previous error byte is now zero. This does not establish physical
presence or absence of the second device. POS was restored and the separate
return probe answered `OK`. No new read/reset/write command was issued in this
capture.

The [0667-85 installation guide hosted by its author](https://www.franken-online.de/ymmv/files/IBM0667-85.pdf)
identifies a 34-pin control connection, 20-pin data connection, termination pack,
and SW1 options for motor start, sector size and drive selection. This is a
third-party installation guide, not an IBM-issued manual; do not apply settings
until the installed model and existing switch positions are verified. The
controller's original IBM technical reference independently documents the
separate control and data interfaces on printed pages 50–51. Ready/selected
status alone cannot prove continuity/function of every read-path signal.

The next useful evidence is a non-invasive view of both cable ends and the
installed drive's switch/terminator area, without disconnecting or changing
anything live. No new software-only workaround has been established by the
model suggestion. In particular, guessing geometry from nominal model capacity
does not resolve the controller's failure to obtain device information.

### Additional software-only positioning and translation probes

Physical inspection is not a prerequisite for every remaining diagnostic. Two
more documented, non-writing commands were qualified and executed through the
same bounded receiver:

- `--seek-zero` sends `4605 0000 0000 0000` (Seek to RBA zero). IBM documents
  that this positions the heads but does not verify final position. The command
  failed here, so it does not establish that any physical movement occurred.
- `--translate-zero` sends `460B 0000 0000 0000` (Translate RBA zero). Although
  IBM documents its use during defect-management workflows, this command alone
  performs address translation, not formatting or defect-map modification.

The assembler allows only 3 (Read Verify), 5 (Seek), and 11 (Translate RBA) for
this four-word no-DMA command path. The reserved word is zero for Seek/Translate;
Read Verify retains its one-block count. Twenty-one emulator tests now cover the
exact streams and restoration paths, including these two additions.

Live [Seek](../../reports/pc004-2026-11-30-esdi-seek-zero/result.json) returned
`0705 0C00 1A16 0D40 0000 0000 0000`, and
[Translate](../../reports/pc004-2026-11-30-esdi-translate-zero/result.json) returned
`070B 0C00 1A16 0D40 0000 0000 0000`. Both are failure status blocks with the
same missing-device-configuration error, not a successful seek or a valid
translated address. All other error fields are preserved without inferring
geometry or a physical position.

A [second soft reset](../../reports/pc004-2026-11-30-esdi-second-soft-reset/result.json)
returned EAh/0100h, no self-test error. IBM's printed page 47 distinguishes the
first soft reset after a successful hardware reset (which may bypass onboard
diagnostics) from later soft resets (processed normally). This second reset
therefore exercises the documented normal diagnostic sequence; it is still not
a hardware reset of the adapter or a reset of the PS/2 itself.

All three operations restored POS and passed a fresh `OK` return probe. These
results do not prove every software avenue is exhausted, nor do they prove the
drive itself is mechanically faulty. The additional command descriptions are
in the IBM ESDI reference, printed pages 29 and 31–32.

The [configuration retry after the second reset](../../reports/pc004-2026-11-30-esdi-configuration-after-second-reset/result.json)
also completed within the longer polling budget. Device 0 again reported
`0709 0C00 1A16 000A 0000 0000 0000`; device 1 reported
`0729 0C00 0310 000A 0000 0000 0000`. No usable geometry was returned.
POS was restored and the follow-up probe returned `OK`.


### Hardware reset and offline firmware inspection (2026-11-30)

`--hard-reset` now writes 80h to Basic Control (3512h), holds it for five
million IN/LOOP iterations, then writes 00h to release reset with DMA and
adapter IRQ disabled. The delay is specific to this 16/20 MHz 386, not a
portable calibrated timer. Reset completion polling is bounded at twenty
million iterations. All exits retain the existing POS and CPU-state cleanup.
Reset can cancel a command-in-progress (BSR bit 5); it still refuses DMA,
interrupt-pending, Busy, or CIR-full states. No host reset or media write occurs.

This follows the hardware/soft-reset distinction in IBM's ESDI reference,
printed pages 15 and 47. The historical Linux [ps2esdi driver](https://kernel.googlesource.com/pub/scm/linux/kernel/git/ralf/linux/+/refs/tags/linux-2.5.30/drivers/block/ps2esdi.c)
also asserts 80h, waits two seconds, then releases reset (with IRQ enabled in
that interrupt-driven implementation). Our bounded polling implementation
keeps adapter IRQ disabled. Twenty-five emulator tests cover the resulting
port writes, success, reset timeout, inventory refusal, cancellation of an
outstanding command, and register/POS restoration.

The [live hardware reset](../../reports/pc004-2026-11-30-esdi-hardware-reset/result.json)
returned EA/0100 with no self-test error, restored POS 14/27, and returned OK.
The subsequent [device-status query](../../reports/pc004-2026-11-30-esdi-status-after-hardware-reset/result.json)
returned device 0 status 1800 (ready/selected, error zero), versus the earlier
1A16. This cleared error did not establish usable configuration.

The [configuration retry](../../reports/pc004-2026-11-30-esdi-config-after-hardware-reset/result.json)
exceeded the original host's 45-second response timeout. Its late ESI1 report
was recovered without flushing the input or resending: stage 4 (bounded
controller completion timeout), POS restored, and a fresh OK return probe.
See late-info.bin and late-return.json in that directory. The original failure
report is retained. The host response allowance is now 180 seconds, because
CPU polling bounds are not wall-clock seconds. The payload bounds are unchanged.

A separate [pending-completion wait](../../reports/pc004-2026-11-30-esdi-pending-after-hardware-reset/result.json)
also timed out with BSR 20h (command in progress), restored POS and returned OK.
Thus neither the ready indication nor a longer wait recovered geometry.

[Offline firmware notes](../../reports/pc004-2026-11-30-esdi-firmware-inspection/README.md)
record archive-image hashes and a small manual 8051 trace: one 16h path tests a
cached validity bit before returning the error. This is evidence against
counting every failed command as an independent physical read attempt. It is
not proof of the initial failure's cause or of a safe firmware workaround.
No ROM image was written to the controller.

The subsequent [soft-reset recovery call](../../reports/pc004-2026-11-30-esdi-soft-reset-recover-pending/result.json)
first captured the delayed configuration completion: ISR 0Ch and status
`0709 0C00 1A16 0D40 0000 0000 0000`. Therefore the command eventually failed
with the original error; it was no longer pending when the reset was issued.
The soft reset then returned EA/0100, with restored POS and a fresh OK.

The [configuration retry after hardware plus soft reset](../../reports/pc004-2026-11-30-esdi-config-after-hardware-and-soft-reset/result.json)
also reached the payload's bounded completion timeout. With the extended host
allowance, its complete report and fresh OK were received normally. A final
soft reset was issued to clean up the outstanding command before leaving the
adapter disabled; its result is recorded in
[final cleanup](../../reports/pc004-2026-11-30-esdi-final-cleanup-reset/result.json).
No geometry or sector contents were recovered in this sequence.

Final cleanup captured that retry's late failure before resetting:
`0709 0C00 1A16 000A 0000 0000 0000`. The reset returned EA/0100, restored POS
14/27, and passed OK. Thus both post-hardware-reset configuration attempts
ultimately returned 16h; the receiver remained usable throughout.

### Configuration handshake investigation and IBM adapter wrap

The [completed firmware/diagnostic investigation](../../reports/pc004-2026-11-30-esdi-firmware-inspection/README.md)
traces initialization, serial configuration exchanges, cached status, the host
command table, and IBM's ESDI.DGS. The immediate lead is drive 0's persistently
clear Seek/Command Complete input, despite Ready and Selected. That input gates
configuration acquisition. It is carried on pin 3 of the 20-pin data cable.

Two additional strictly adapter-only operations are now available:

- `--adapter-wrap`: `06F2 0006`, the IBM BIOS AX=1C06 interface-wrap test.
- `--adapter-diag-status`: `06F4 0000`, retrieve its saved diagnostic status.

Assembler guards reject these diagnostic opcodes unless ADAPTER_ONLY is set;
subfunction 6 is fixed, so no drive write/verify/seek diagnostics are exposed.
Thirty emulator tests qualify the streams, timeout, captured precheck result,
build guards, and existing recovery paths.
The wrap returned 1Eh at its selection precheck, a result ESDI.DGS explicitly
accepts. It did not complete the full wrap test and does not establish that the
adapter is faulty. A cleanup reset and final status query both returned to
BASIC; all four live calls restored POS and passed fresh OK probes.

`inspect_esdi_firmware.py` reproduces the static byte evidence and dispatch tables
from separately downloaded archive binaries. It has no serial or hardware access.

### Read-only floppy status

`run_floppy_status.py --port /dev/cu.usbserial-2110 --output NEW_DIRECTORY`
uses the existing map guard, uploads `floppy_status.asm`, captures sixteen samples
of the PS/2 floppy status/control-read ports, then verifies a fresh `OK` return.
It never accesses the command/data FIFO or writes floppy, DMA, POS or CMOS ports.
The [initial empty-drive capture](../../reports/pc004-2026-11-30-floppy-empty-status/README.md)
found MSR 80h (idle, ready for a command). DOR readback FFh is not qualified for
restoring control settings on this machine. This probe does not read media or
establish that a diskette is formatted. Two emulator tests cover read-only access,
CPU-state restoration and bounded UART timeout.

### Floppy media reads

`run_floppy_id.py` adds bounded MFM Read ID and one-sector non-DMA reads on
cylinder zero by default. Use `--head 0|1`, `--rate 0|2` (500/250 kbps), and optionally
`--read-sector --sector 1..18`, with the usual `--port` and new `--output` directory.
It checks the PC004 map, refuses a busy controller/running motor, stops motors
on completion, resets on timeout, and requires a fresh BASIC `OK` probe.
`success` means capture/return; `id_read_success` or `sector_read_success` records
the media outcome. Sector candidates must be interpreted with `data_count` and
status: a zero-filled failed candidate is not data recovered from disk.

`--dma-read --read-sector --position` selects a PS/2 channel-2 DMA reader
based on PC004's installed BIOS. It uses a hardware transfer count and EOT=18,
spaces command/result bytes, and requires normal completion plus a completed
DMA count. Channel address/count/mode are saved, restored and compared; channel
2 is left masked, and the next BIOS disk call reprograms/unmasks it. DMA status
is not read because reading it clears other channels' latched status. This mode
is read-only and uses the same bounded controller reset/position recovery and
scratch buffer as the existing reader. See the
[installed-BIOS audit](../../reports/pc004-2026-12-01-floppy-bios-audit/README.md).

PC004 [read C0/H1/R5 successfully](../../reports/pc004-2026-11-30-floppy-sector-h1-r5/README.md)
at 500 kbps: 512 zero bytes without CRC/overrun errors. Head 0 ID and boot-sector
reads returned missing-address-mark errors. No media writes or boot occurred.
The report documents end-of-track termination, scratch memory, volatile FDC
settings, IRQ behavior and the twelve passing floppy emulator tests.

### Authorized cylinder-zero format trial

`run_floppy_format.py --format-track --head 0|1 --port PORT --output NEW_DIRECTORY`
is destructive: it formats one cylinder-zero track as 18 MFM sectors of 512 bytes
at 500 kbps, filled with F6h. It requires an explicit format flag, checks the PC004
map, refuses a busy controller/running motor/nonzero track, and returns with
motors off. It does not perform a full-disk or FAT12 filesystem format.

Add `--dma` for the positioned DMA format variant: it recalibrates to cylinder
zero, transfers exactly 72 CHRN bytes through channel 2 with terminal count,
and checks address/count/mode restoration. It leaves channel 2 masked. As with
all formats, controller success requires an independent readback to establish
that the resulting track is readable. This option formats only the selected
head of cylinder zero.

The owner-authorized [trial](../../reports/pc004-2026-11-30-floppy-format-c0-h0/README.md)
reported successful formatting on both sides. Side 1 read back the new F6 pattern;
side 0 still failed with missing address marks. Work stopped at cylinder zero,
and the owner elected to try another diskette. All four operations passed fresh
BASIC return probes. Eight new format tests bring the floppy emulator total to 20.

The [replacement-diskette comparison](../../reports/pc004-2026-11-30-floppy-disk2-boot-sector/README.md)
also found side-0 failure: the initial boot-sector read and three owner-authorized
retries timed out. Side 1 returned a valid sector ID and 512 data bytes without
CRC/overrun errors. The replacement was never written or formatted. Every call
returned to BASIC with motors off. Zero index transitions in the pre-command
sampling window also occurred on successful reads, so that observation alone
must not be interpreted as proof of a stopped spindle.

### Documentation and live head-selection audit

`run_floppy_id.py --audit-id --head 0|1 ...` adds Sense Drive Status, conservative
command/result spacing, a 254 ms head-load setting, and live head-select/index
sampling to Read ID. It cannot be combined with a sector read. The
[IBM/Intel documentation audit](../../reports/pc004-2026-11-30-floppy-documentation-audit/README.md)
confirmed the command encodings and observed SRA head-select clear for head 0,
set for head 1. Head 0 still timed out; head 1 returned a valid ID. Missing index
transitions during head 0's wait remain unresolved and can affect timeout versus
missing-address-mark reporting. These findings narrow software hypotheses but
do not prove a defective head. Twenty-three floppy emulator tests pass.

A [third-diskette comparison](../../reports/pc004-2026-11-30-floppy-disk3-head0-id/README.md)
reproduced the asymmetry with the audited probe: head 0 returned missing address
mark while index pulses were observed during execution; head 1 returned a valid
ID and 512 bytes without CRC/overrun errors. Actual head-select signals matched
both commands. Nothing was written, and all three calls returned to BASIC with
motors off. The third diskette's independent known-good status is unconfirmed.

A [fourth diskette from another batch](../../reports/pc004-2026-11-30-floppy-disk4-head0-id/README.md)
also failed Read ID on side 0 with index pulses present. Side 1 returned sectors
successfully, including a coherent, checksum-verified VFAT `System Volume
Information` directory entry at the conventional FAT12 root location. The boot
sector/BPB remains unavailable, so the filesystem layout is still an assumption.
No media writes occurred; all four calls returned to BASIC with motors off.


### Positioned floppy reads and adapter-buffer DMA follow-up

The [storage follow-up](../../reports/pc004-2026-11-30-storage-followup/README.md)
adds `--position --cylinder 0..79` to `run_floppy_id.py`. It verifies recalibration
and seek completion, then attempts two recalibrations before every return.
Stop a sequence on `position.restore_failed != 0`, failed return, non-idle MSR,
or a motor left enabled. The seven positioning bytes extend the existing
header; sector data still follows the entire header. No media writes are added.
The current disk failed Read ID on side 0 at cylinders 0, 1, 40 and 79; side 1
returned valid IDs and complete sectors at the three additional cylinders.

`run_esdi_info.py --buffer-probe` tests adapter-only Read Buffer readiness without
DMA. `--buffer-read` and `--buffer-write` transfer exactly 512 bytes of volatile
adapter RAM through DMA channel 5; these are not HDD read/write commands.
`--pattern 0xa500|0x5a00` selects 256 consecutive test words. Read scratch is
prefilled with the opposite pattern. `--buffer-write --restore-buffer FILE`
restores an exactly 512-byte saved buffer. Each operation still requires a fresh
map guard and BASIC return probe. Always inspect `buffer_transfer_success`,
`success`, and the saved bytes before declaring a pattern test passed.

The DMA header is the existing 194-byte ESI1 report, followed by six saved DMA
address/count/mode bytes, two final-count bytes, then 512 scratch bytes. Address,
count and mode are restored, adapter DMA disabled, channel 5 left masked, and
adapter POS restored. Other installed adapters must be disabled. The original
mask bit is not recoverable through this interface, so this preserves BASIC's
usable session rather than every volatile hardware bit. Timeout handling may
need the bounded adapter-only hardware reset; that reset now allows a Busy
latch only while DMA is disabled. Never reset the computer to recover the runner.

The follow-up report records raw captures, pattern comparisons, and cleanup.
The complete PS/2 emulator suite currently has 108 passing tests, including
positioning, failed seeks/restoration, buffer DMA completion/timeout/refusal,
register preservation, scratch bounds, and original-buffer restoration copying.

### Full ESDI adapter-buffer pattern test

`run_esdi_buffer_test.py --port PORT --output NEW_DIRECTORY` qualifies and tests
IBM's 16 KiB buffer range for PC004. It saves a local original and a verified
backup at physical 24000h–27FFFh, tests nine patterns using scratch at
20000h–23FFFh, then restores and reads back the original. Each operation checks
return to BASIC. Writes target volatile adapter RAM only.

The [full-buffer report](../../reports/pc004-2026-11-30-esdi-buffer-full/README.md)
explains the IBM diagnostic size lookup, captures, recovery behavior and limits.
The runner stops blind uploads if serial framing is uncertain; preserve its
`original.bin` and the machine's RAM backup in that case. The PS/2 automated
suite now has 118 passing tests.

### ULSI coprocessor qualification

`run_fpu.py --port PORT --output NEW_DIRECTORY` reads CR0, BIOS equipment,
NPX status/control and verifies return to BASIC. Add `--arithmetic` for a
state-preserving 387 test: arithmetic, square root, sine, all eight stack
registers, four rounding modes and a targeted precision-control check.
A temporary chained IRQ0 watchdog guards interruptible waits; no CR0/PIC/PIT
settings are changed. The final IVT and complete NPX save images are compared.

The [PC004 ULSI report](../../reports/pc004-2026-11-30-fpu-ulsi/README.md)
identifies the photographed US83C87 DX/DLC (`10501`, `9401A3A`). Basic tests
passed and all 94 saved state bytes matched after restoration. The chip accepts
reduced-precision control bits but retains extended precision in the tested
calculations, matching historically reported ULSI behavior. This compatibility
result is recorded separately from basic functionality.

### CPU clock estimate

`run_cpu_clock.py --division --port PORT --output NEW_DIRECTORY` times three
alternating pairs of bounded DIV r16/r32 streams against the existing BIOS
clock. No timer or interrupt configuration is changed; registers, map and IVT
are checked and every payload returns to the resident BASIC receiver.

The [PC004 measurements](../../reports/pc004-2026-11-30-cpu-clock-division/README.md)
support a nominal **16 MHz** operating clock: approximately 15.4–15.8 MHz from
software instruction timing, including overhead. The photographed `-20` is a
CPU rating. These are not direct oscillator measurements. The initial AAD model
disagreed and is excluded; the decoder refuses to average inconsistent streams.
The complete PS/2 automated suite has 131 passing tests.

`run_fpu.py --clock --port PORT --output NEW_DIRECTORY` adds a ULSI-specific
clock cross-check. It times paired FSQRT streams on zero and one and uses their
latency difference to reduce shared overhead. The existing state-preserving
NPX wrapper is reused, with a 240-tick watchdog per sample and the separate
36-tick restoration deadline. The [live report](../../reports/pc004-2026-11-30-fpu-clock/README.md)
records approximately 16.17 MHz in all three pairs, consistent with the Model
80's nominal synchronous 16 MHz CPU/NPX clocks. This is not an exact oscillator
measurement. Original state, IVT and BASIC return passed; 134 PS/2 tests pass.

## Resident monitor and automated rehearsal (2026-12-01)

The optional `ravi.backends.ps2` backend installs a resident 386 monitor through
this same ROM BASIC receiver. BASIC and the original 1-KiB path remain available.
The implementation is experimental: Linux emulator rehearsal and instruction-level
fault tests are recorded below; PC004 hardware and a macOS host have not yet been
qualified. The host automation uses Python Unix sockets on both Linux and macOS.
No DOS image, guest memory injection, or manual keyboard focus is needed.

Install NASM and the package (`python3 -m pip install -e .`). With `receiver.bas`
running at 9600 8N1, start a new monitor session:

```sh
python3 -m ravi.backends.ps2 --port /dev/ttyUSB0 --output build/ps2-monitor-session
```

On macOS use the appropriate `/dev/cu.*` device. The output directory must be new.
It contains the exact bootstrap/monitor binaries, binary TX/RX logs, and the most
recent request ID in `session.json`. Commands accept decimal or `0x` numbers:

```text
identify
map
read 0xf0000 0x10000 bios.bin
write 0x20000 data.bin
upload payload.bin
call
test 0x20000 0x100
extended
read 0x190000 0x100 high-before.bin
test 0x190000 0x100
read 0x190000 0x100 high-after.bin
exit
```

`extended` qualifies a range; it does not test it. An end of zero refuses all
extended access. The current decoder requires the FEFF Model 80 Type 1 planar,
known presence encodings for its two 1/2-MiB connectors, idle setup selection,
and agreement with BIOS INT 15h/AH=88 and the E0h split address. The accessible
end is the minimum of these bounds. Expansion-card RAM, the remapped conventional
hole, and unknown planar layouts are excluded. In the 2-MiB rehearsal BIOS reports
1408 KiB above 1 MiB, but only 100000h..1FFFFFh is admitted. No E820 assumption is
made for this 386 BIOS.

The `test` command works in aligned 256-byte blocks. It saves two resident copies,
writes 00/FF/AA/55 and walking-one patterns, restores the original, and verifies
restoration. High access temporarily gives FS a flat 386 descriptor, checks A20
using reversible writes at 80000h/180000h, masks IRQs during each bounded operation,
and restores CR0, FS's real-mode base/limit, GDTR, IDTR, flags and the original A20
bit before serial output. It does not leave unreal mode active while waiting for
host input or executing payloads. NMI is recorded with a private vector; a protected
transition fault locks the monitor instead of returning to BASIC. These paths still
need physical NMI/parity and DMA qualification; arbitrary active bus-master DMA is
not made safe by masking CPU interrupts. Use the clean ROM BASIC environment.

A failed pattern comparison can return `FAILED` after successful restoration.
`RESTORE_FAILED` retains both backups and refuses other operations except identity
and explicit `recover 1` or `recover 2`. A transition fault has no valid backup and
refuses recovery. A timeout, malformed reply, or lost connection marks the host
session uncertain: there is no automatic command replay, reset, or return to BASIC.
`resync` drains stale traffic and attempts a new read-only identity transaction; it
never repeats the previous operation. After a host process ends, reconnect only
with its recorded last request ID:

```sh
python3 -m ravi.backends.ps2 --port /dev/ttyUSB0 --output build/ps2-reconnect \
  --attach --last-request 123
```

This path never uploads a bootstrap. A wrong or unavailable request ID is not a
reason to send another legacy upload to a possibly resident monitor. Request IDs
are monotonic 1..65535 and do not wrap. Exit/reinstall before exhausting them.

### Memory layout and payload ABI

| Physical range | Use |
| --- | --- |
| 00000h..1FFFFh | IVT/BDA/BASIC and low-memory diagnostic domain; monitor writes refused |
| 20000h..5FFFFh | General scratch and existing ESDI buffers |
| 60000h..6FFFFh | Existing relocation workspace; ordinary monitor writes refused |
| 70000h..7EFFFh | Payload, maximum 60 KiB |
| 7F000h..7FFFFh | Payload stack reservation |
| 80000h..8FFFFh | Scratch; A20 probe preserves the word at 80000h |
| 90000h..9BFFFh | Resident monitor, two backups and private stack |
| 9C000h upward | Guard/EBDA/device regions; ordinary writes refused |

Bootstrap checks BASIC CS/DS/SS=0060, conventional/EBDA bounds, and that no IVT
entry targets 20000h..9BFFFh. It echoes the resident image, verifies its CRC and
sends `RDY1` before accepting the first framed command. Upload performs full
readback and seals the payload with a CRC; CALL checks that seal again. Payloads
enter at 7000:0000 with DS=ES=SS=7000, FS=GS=0, DF clear, IRQs enabled, and a private
stack. They must return with RETF and preserve hardware/interrupt configuration.
Far CALL 9000:0003 appends AL to framed diagnostic output while preserving registers
and flags. Output flushes at 256 bytes and on RETF, avoiding per-byte frame overhead
for 16-KiB ESDI captures. Uploaded code is trusted, not sandboxed; the monitor's write guards
cannot constrain arbitrary instructions in a payload.

Frames are `A5 5A`, version byte 1, opcode/status byte, little-endian 16-bit request
ID and body length, body (maximum 256 bytes), then little-endian CRC16-CCITT
(initial FFFFh, polynomial 1021h) over version through body. Opcodes are identity,
read, write, seal, call, exit, map, test, recover and extended-info (1..10).
Status 80h carries CALL output; status 0 terminates a successful transaction.
Statuses 1..6 denote malformed, range, unsealed, unsupported, failed and restoration
failure. Bad CRCs, incomplete packets and duplicate/old IDs never execute a command.
Parser and UART waits are bounded. Host response deadlines are wall-clock based.

### Existing diagnostic runners

All `run_*.py` runners accept `--backend basic|monitor`, defaulting to `basic`.
Start them from the running BASIC receiver, not an already-installed interactive
monitor. The monitor backend installs once, executes the selected diagnostics,
exits, and verifies BASIC by uploading the original OK probe again. For example:

```sh
PYTHONPATH=src python3 tools/ps2_basic/run_inventory.py \
  --backend monitor --port /dev/ttyUSB0 --output build/ps2-inventory-monitor
```

`monitor_output.inc` adapts UART OUT instructions to the framed output service;
non-UART I/O retains its original behavior. Legacy builds keep their original
binary layout. Region tests exclude the live payload and resident monitor.
`run_relocation.py --backend monitor` explicitly exits to BASIC for the existing
relocation diagnostic, then reinstalls/exits the monitor only after a verified
successful return. Its relocation binary is deliberately not rewritten for the
new ABI. Timing, floppy media operations, ESDI/DMA and FPU results still need
qualification on PC004 with this backend; emulator success is not hardware evidence.

### Building and running the cold-boot rehearsal

Use 86Box source commit `ba20e1d55b25e524341dd79b3b44c03c6ab33c19`, built with
`AUTOMATION=ON`. Released 6.0 predates the required Type 1 machine profile; the
pinned development tree has both that machine and a shared Linux/macOS automation
socket. Consult the pinned [automation specification](https://github.com/86Box/86Box/blob/ba20e1d55b25e524341dd79b3b44c03c6ab33c19/doc/specifications/automation.md)
and [build instructions](https://github.com/86Box/86Box/tree/ba20e1d55b25e524341dd79b3b44c03c6ab33c19).
The planar decoder follows the Type 1 mapping in
[the pinned machine implementation](https://github.com/86Box/86Box/blob/ba20e1d55b25e524341dd79b3b44c03c6ab33c19/src/machine/m_ps2_mca.c).

A minimal SDL build can be configured with:

```sh
cmake -S /path/to/86Box -B build/86box \
  -DAUTOMATION=ON -DSDL2=ON -DQT=OFF -DLIBRASHADER=OFF \
  -DRTMIDI=OFF -DFLUIDSYNTH=OFF -DMUNT=OFF -DSOUNDCANVAS=OFF \
  -DDISASM=OFF -DDISCORD=OFF -DCMAKE_BUILD_TYPE=Release
cmake --build build/86box --parallel
```

Install the upstream platform build prerequisites first. Linux needs a display
(e.g. Xvfb); macOS can use its ordinary SDL window. Supply your ROM root containing
`machines/ibmps2_m80/{72X7550.BIN,72X7553.BIN,72X7556.BIN,72X7559.BIN}`. ROM images
and emulator binaries are not distributed in this repository. Then, on either OS:

```sh
PYTHONPATH=src python3 tools/ps2_basic/rehearse.py \
  --emulator /path/to/86Box --roms /path/to/roms \
  --output build/ps2-rehearsal
```

The harness creates fresh CMOS/configuration, boots the 16-MHz Type 1 with 2 MiB,
presses F1 through POST, types `receiver.bas`, verifies a legacy probe, installs the
monitor, uploads and calls a >1-KiB payload, executes migrated map/POS/FPU/floppy
status probes, tests preserving conventional/extended blocks, checks CPU/A20 state
restoration and absence of unexpected resets, then proves return to BASIC with a
second legacy probe. It saves screen text/PNG, automation JSONL, UART TX/RX, exact
binaries/responses and JSON results including executable and ROM SHA-256 hashes.
No reference-disk image or preseeded NVRAM is needed.

Run the instruction-level and host regression tests separately:

```sh
python3 -m pip install unicorn
PYTHONPATH=src python3 -m unittest discover -s tests -p 'test_ps2*.py'
```

Unicorn tests cover CRC rejection, duplicate suppression, protected ranges,
bootstrap installation/return, sealed CALL output, preserving high/low RAM,
pattern faults, failed restoration and explicit recovery. They do not model real
A20 electrical behavior or the MCA bus. The 86Box run adds real BIOS/keyboard/UART
execution. The checked-in [rehearsal summary](rehearsal-linux.json) records the Linux result; the same
command still needs an actual macOS run. Future PC004 qualification should begin
with identity/map/exit and the legacy probe, then a small conventional test, then
one extended block with before/after dumps and confirmed return to BASIC. Expand
coverage only after each stage succeeds; preserve every session's logs.

## Contiguous floppy reads (2026-12-01)

`run_floppy_id.py --read-sector --sector 1 --sectors 18` reads a whole
18-sector side of one track, using 9,216 bytes at 20000h..223FFh. Ranges that
cross sector 18 are rejected. Default reads still request one sector. Add
`--head-load-ms 254` for the longer settling setting (milliseconds at 500 kbps;
twice that at 250 kbps), and `--spin-polls 300000` for the shorter PC004-specific
spin/seek polling delay. The original 3,000,000-iteration default remains.
Positioning, bounded cleanup, and separate BASIC return probes are unchanged.
A failed multi-sector read remains a candidate; do not treat its padded output
as a valid image. See the [live recheck](../../reports/pc004-2026-12-01-floppy-track0-head1/README.md).

## Bootable serial receiver (PC004)

`floppy_boot.asm` fits the receiver in one boot sector, relocates itself to
0060:0000, initializes COM1 to 9600 8N1, and displays `RAVI COM1 9600 ready`.
It accepts the same 1,024 RAM-echoed bytes and single G execution command as
`receiver.bas`, calling 0060:0949 with SP=FFF4 and returning to reception.
Existing default-backend diagnostics and the resident-monitor bootstrap can
therefore use it without BASIC typing. This is a standalone receiver, not ROM
BASIC; exiting the uploaded monitor returns to the receiver. Its RAM receive
waits time out and restart reception; after an uncertain transfer stop the host
and allow the receive timeout before resynchronizing. The legacy sender's
Ctrl+Break/RUN hint applies only to actual BASIC. Rebooting from the diskette
also restores this receiver without retyping.

The boot sector preserves bytes 11..61 (BPB/extended BPB) and uses the reference
signature `20 33 79` at offsets 8..10. This marker was verified against Bob
Eager's [REFSTAMP](https://ps-2.kev009.com/tavi/ps2pages/refstamp.html): its COM
program compares three bytes at boot-buffer offset 8 with that constant.
The disk contains a receiver, not IBM configuration software, and does not fix
CMOS settings. A POST configuration prompt may still require F1.

`install_floppy_boot.py` requires an exact saved 512-byte expected boot sector,
an unused report directory and explicit `--write-boot-sector`. It rereads and
matches the current disk, saves the original sector, stages and echoes the new
512 bytes in RAM, writes C0/H0/R1 once, verifies return, and rereads the physical
sector for an exact comparison. It never formats, rewrites automatically, or
reboots the computer. Read-only preimage/readback checks allow up to three
attempts after a complete response and successful return/restoration; uncertain
serial framing stops immediately. Only the installer builds the restricted WRITE_BOOT
payload; ordinary reader commands remain read-only. Filesystem metadata and
other disk sectors are not written. Keep the saved original for restoration.

The CPU tests cover boot entry at both 0000:7C00 and 07C0:0000, two consecutive
legacy probe executions with the expected call registers, staging bounds and
register preservation, and sector writer success/timeout/overflow/seek failure.
These are distinct from a physical cold-boot test, which requires restarting
PC004 with the prepared disk inserted.

## Offline ESDI initialization experiment kit

The [initialization report](../../reports/pc004-2026-12-01-esdi-init-experiments/README.md)
records a successful Model 80 reference-disk configuration and read-only BIOS
query in 86Box, real IBM BIOS control-flow tests, and sixteen bounded raw-init
profiles. `prepare_esdi_init.py` builds both receiver variants, a DOS BIOS probe
and a pristine reference-image copy without opening a hardware port.

`run_esdi_info.py --init-profile NAME` selects one prepared experiment;
`run_esdi_init_campaign.py` runs the bounded matrix later on an explicitly
selected port and stops on transport/protocol/restoration failures. These
retain the existing exact disabled-inventory guard and POS restoration.
`capture_success` is separate from `device_configuration_success`. Consult the
report for the configured-BIOS path, emulator limitations and reproduction.

The [firmware-backed 86Box progress report](../../reports/pc004-2026-12-01-esdi-mcu-reset/README.md) records the verified 80C31 reset probe, the first unresolved adapter self-test, and the remaining work through IBM low-level format and DOS boot.

## PC004 complete CMOS backup and guarded recovery

The preserved snapshot is in
`reports/pc004-2026-12-02-cmos-backup/backup`: all 64 main CMOS bytes and all
2,048 extended CMOS bytes, plus BIOS identity, slot IDs and a SHA-256 manifest.
Two independent captures agree on configuration; only clock/RTC status bytes
changed. The password area was unlocked. Both stored CRCs validate (main CB5D,
extended 0D85). This preserves the current configuration, including unresolved
memory/disk POST faults; it does not repair those faults.

Boot the RAVI serial diskette and use the same cards in the same slots. From the
repository root, first run the non-writing guard check (use a new output directory):

```sh
.venv/bin/python tools/ps2_basic/cmos_backup.py restore \
  --port /dev/cu.usbserial-2110 \
  --backup reports/pc004-2026-12-02-cmos-backup/backup \
  --output reports/pc004-cmos-recovery-check
```

To restore, use another new output directory and add `--apply`. The tool first
captures the current contents, restores extended CMOS in four verified chunks,
then restores writable main CMOS, and independently captures/verifies the result.
It restores the snapshot clock as well. Read-only RTC registers C/D are skipped.
A mismatch stops the operation without an automatic retry or reboot. Reboot after
a successful restore to apply the saved adapter configuration. This needs the
RAVI diskette, Python and NASM, but no IBM Reference Diskette. A failing battery
still needs replacement for retention across power-off.

Validation: 12 Unicorn/host tests pass, covering the archived snapshot, refusal
guards, readback failures, UART timeouts, RTC cleanup and register preservation.
The archived live dry-run passed and returned `OK`. The first physical restore
exposed a main-CMOS access sequencing bug: immediate readback appeared to pass,
but the independent capture caught unchanged diagnostic status and clock.
The corrected sequence matches the installed BIOS (F000:083Eh/2436h): select,
write, reselect, read. Tests now require a fresh selection for each RTC access.

The corrected physical restore in
`reports/pc004-2026-12-02-cmos-restore-reseated-v2` passed all five steps,
independent double captures, both CRCs and the full configuration comparison.
The original failed attempt is retained alongside it. The subsequent restart applied the saved adapter configuration: memory slot 1
POS F9/02/FE/C3, ESDI slot 8 POS 55/17, and BIOS disk count 1. See
`reports/pc004-2026-12-02-post-restore-reboot`. The owner reported only 164 and
10480, with no 201 on this restart. A read of C0/H0/S1 still returned AH=80h
with all 512 buffer bytes unchanged. Restoring configuration did not resolve
the disk fault.
No HDD operations occur in this recovery path.

## Read-only PC004 HDD imaging at 115200

`image_esdi.py` captures the qualified 143,360-sector disk (70 MiB) through
BIOS AH=02 only, using 64 KiB batches in 50000..5ffff. Each BIOS call reads one
32-sector logical track; no call crosses a track or DMA 64 KiB boundary.
The map guard also protects uploaded code at 24000..247ff. The RAM session uses
115200 baud and returns to the ordinary 9600 receiver on a clean stop.

The target sends run-length-compressed bytes and a CRC32 of the original data.
The host expands and verifies each batch, appends/fsyncs `disk.img`, then commits
its SHA-256 to `batches.jsonl`. Only verified batches advance the checkpoint.
The image is deliberately gitignored; keep this directory to preserve the data.
The journal and tooling are tracked. An interrupted, uncommitted image tail is
trimmed on resume; a hash mismatch in a committed batch stops recovery.

Start or resume with the same command after RAVI is available at 9600:

```sh
.venv/bin/python tools/ps2_basic/image_esdi.py \
  --port /dev/cu.usbserial-2110 \
  --output reports/pc004-2026-12-02-hdd-image
```

Ctrl+C (or SIGINT to the process ID in `result.json`) stops after the current
verified batch and checks return to RAVI. Wait for `return_probe: OK` before
power-off; do not run another serial tool concurrently. With the dead battery,
a later power-on requires the saved CMOS restoration and a warm restart first.
`--max-batches N` limits a session without discarding its checkpoint. On resume,
all committed batches are hash-checked and a fresh MBR read must match the
previously captured disk identity. Transport or BIOS errors stop without
writing substitute sectors or issuing controller resets. A completed image
gets a full SHA-256 and a second local verification against the batch journal.

Validation: eight imaging emulator/host tests cover CHS transitions, the disk
end, full-size buffers, long RLE runs, escape bytes, CRC corruption, disk errors,
ROM guards, UART timeout, register recovery and resumable-file integrity.
Seven fast-session tests include code-only calls, withheld commits and recovery.
The first live 128 KiB trial passed and returned to 9600; its report is retained
as `trial-result.json` in the image directory.
