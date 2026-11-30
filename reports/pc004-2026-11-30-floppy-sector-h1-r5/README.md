# PC004 floppy: a sector successfully recovered

The owner inserted a diskette, identified it as 1.44 MB, and confirmed hearing
the motor run. We successfully read a sector ID and all 512 data bytes from
cylinder 0, head 1, sector 5 at 500 kbps. The data bytes are all zero. This
establishes a working controller/drive/media read path on that side at this
location, not a healthy entire diskette or drive. Nothing was written or booted.

## Live sequence

All reports below are sibling directories prefixed `pc004-2026-11-30-`.
All calls passed their memory-map guard and a separate fresh `OK` return probe.

| Report suffix | Operation | Result |
| --- | --- | --- |
| floppy-inserted-status | Register snapshot | MSR 80h, idle |
| floppy-id-500 | Head 0 Read ID, 500 kbps | `40 01 00 00 FF 01 00`: missing ID address mark |
| floppy-id-250 | Head 0 Read ID, 250 kbps | Same missing-address-mark result |
| floppy-id-head1-500 | Head 1 Read ID, 500 kbps | `04 00 00 00 01 05 02`: C0/H1/R5, 512 bytes |
| floppy-sector-h1-r5 | C0/H1/R5 read, 500 kbps | 512 bytes, `44 80 00 00 01 05 02` |
| floppy-boot-sector | C0/H0/R1 read, 500 kbps | Zero bytes, `40 01 00 00 00 01 02` |

Read Data uses non-DMA polling, with end-of-track set to the requested sector.
The successful read reports ST1=80h (end-of-track) and ST0 abnormal termination:
there is no DMA terminal-count signal in this one-sector polling operation.
We accept this specific termination only with all 512 bytes received and no
other ST1 errors, no ST2 errors, and no ST0 equipment/not-ready/invalid status.
There was no CRC error or overrun. This is a qualified data-read outcome, not a
claim of normal ST0 termination.

The successful sector's SHA-256 is
`076a27c79e5ace2a3d47f9dd2e83e4ff6ea8872b3c2218f66c92b89b55f36560`.
The failed boot-sector artifact has the same hash only because the scratch buffer
was initialized to zeros: **its data_count is zero, so none of those bytes were
read from disk**. Do not treat that candidate as an empty/zero boot sector.

The extended captures observed 96–98 index-signal transitions during motor spin
and motor-enable 0 set in Status B. Sampling is not calibrated for RPM. Final
Status B motor bits were clear, and final MSR was 80h in the qualified calls.
No filesystem could be identified because the boot sector was not recovered.

The first 500 kbps ID payload checked idle immediately after reading the last
result byte. It captured the seven-byte media error but saw a transient busy
status, took its reset cleanup path and returned final MSR 10h. The next call
found MSR 80h. The implementation now waits boundedly for idle after result
consumption and cleanup; emulator tests model this settling interval. The first
report remains unmodified. Early ID packets were 18 bytes; index instrumentation
expanded them to 22 bytes. Sector packets are 536 bytes: 24-byte header plus a
512-byte buffer. Payload hashes preserve version identity.

## Recovery and limits

`floppy_id.asm` permits only rate codes 0/2 (500/250 kbps), heads 0/1, and sector
numbers 1..18. Cylinder is fixed at zero. It refuses a non-idle controller or
already-running motor, enables motor 0, issues Specify and Read ID or Read Data,
and stops motors before transmitting the report. Timeout resets the floppy
controller, drains available reset status, and stops motors. All polling is
bounded. There is no write/format/seek opcode and no DMA programming.

The host checks the previously qualified PC004 map. Sector reads overwrite only
scratch physical 20000..201FF in addition to payload state and its stack; this
is outside BASIC and the serial receiver. CPU registers (including full 32-bit
registers), segments and flags are restored. IRQ6/PIC/IVT routing is unchanged;
CLI prevents BIOS interference during the operation, and pending completion IRQs
may reach the original BIOS handler after return. Timer ticks can be lost during
polling. Volatile FDC rate/Specify/selection settings are **not** restored to
unknown prior values; the final tested call leaves rate 500 kbps, non-DMA Specify
mode, drive 0 selected, motors off, controller idle. BASIC remains usable.

The ten command-payload emulator tests cover ID, head 1, sector transfer,
controller timeout/reset, busy refusal, UART timeout, delayed idle, full register
restoration, port-write restrictions and an extra incoming byte that must abort
before overflowing the scratch buffer. Two additional snapshot tests pass.
These tests do not emulate the physical drive or asynchronous BIOS IRQ handling;
live fresh-probe success is the return-path evidence on PC004.

The remaining distinction is media versus side-0 read path: a known-good formatted
1.44 MB diskette would be the useful next comparison. This result does not prove
that head 0 is faulty, that the whole diskette is blank, or that all tracks are
readable. No format or writing test has been authorized or performed.

Source: IBM [Hardware Interface Technical Reference, common interfaces](https://www.ardent-tool.com/docs/pdf/84F9735_PS2_Hardware_Interface_Technical_Reference_Common_Interfaces_Oct90.pdf),
Diskette Drive Controller chapter, Read ID, Read Data, Specify, and status-register
sections (the compiled PDF includes September 1991 replacement pages).
