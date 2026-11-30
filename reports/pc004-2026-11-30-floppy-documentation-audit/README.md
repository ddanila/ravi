# PC004 floppy probe: documentation and live signal audit

The owner requested an explicit check for software mistakes before attributing
the two-diskette asymmetry to hardware. The audit found no mismatch in head
selection, command encoding, polling direction, or Read ID use. A slower,
instrumented Read ID variant reproduced the difference and confirmed the actual
head-select output changes. This is evidence against those specific software
causes, not proof that every program/platform interaction is correct or that a
particular head is faulty.

## Primary documentation checked

1. IBM [Hardware Interface Technical Reference, common interfaces](https://www.ardent-tool.com/docs/pdf/84F9735_PS2_Hardware_Interface_Technical_Reference_Common_Interfaces_Oct90.pdf),
   Diskette Drive Controller chapter. The available compiled copy contains
   September 1991 replacement pages: printed pp. 1–10 (types/registers),
   12–15 (command parameters/timing), 16 (Format), 18–19 (Read Data/Read ID),
   23–24 (Sense Drive Status/Specify), 28–31 (status), 32–35 (signals).
2. Intel [8272A datasheet, order 210606-001](https://www.threedee.com/jcm/terak/docs/Intel%208272A%20Floppy%20Controller.pdf),
   PDF pp. 4–5 (MSR timing, polling and non-DMA operation), pp. 7–11
   (command definitions, Read ID, Format, Specify). This is the controller-family
   protocol, not a claim that we have identified the precise motherboard chip.

The audit inspected the source, the actual assembled payloads, emulator port
streams and new live results. Normal non-audit sector payloads remain byte-for-byte
identical: C0/H1/R9 still hashes to
`f9705923c9d6efc68e2f261939dbd3219676be250c391ab3faecc81eae5e99a2`.

## Checks and conclusions

| Item | Code / evidence | Assessment |
| --- | --- | --- |
| Drive selection versus head selection | DOR 1Ch selects drive 0, motor 0 on, reset released, reserved bit 3 set. Head selection is separately bit 2 of the command's unit/head byte. | Matches IBM. It is correct that DOR is identical for both heads. |
| Read ID | `4A 00` for head 0; `4A 04` for head 1 | MFM Read ID, correct unit/head encoding. No sector data transfer, DMA request, CHRN matching or terminal-count handling is needed. |
| Read Data | `46 (HEAD*4) 00 HEAD R 02 R 1B FF` | Physical head bit and expected on-media H field agree; C0, 512-byte sectors. N=2 makes DTL irrelevant. |
| Data rate | Port 3F7=0 | IBM's 500 kbps mode for 1.44 MB. Side 1's valid IDs/readbacks independently establish a usable encoding/rate on the tested track. |
| Polling | RQM/DIO checked before every command/result byte; NDM also distinguishes execution data from result bytes | Intel explicitly permits polling instead of per-byte interrupts for non-DMA execution. NDM clears at end of execution. |
| IRQ6 | CLI during the operation, original vector/PIC unchanged | Polling does not require servicing IRQ6 to read data/results; the first result-byte read clears the FDC completion interrupt. A latched PIC interrupt may still be delivered to BIOS after return. Fresh OK probes validate this observed return path, not all possible BIOS contexts. |
| Specify | Normal Read ID `03 DF 10`, sector reads `03 DF 11` | ND=0 for Read ID, ND=1 for sector polling; 16 ms head-load delay at 500 kbps. |
| Turnaround | RQM polled each time | Intel documents 12/24 us RQM timing; the original polls rather than using an assumed fixed ready interval. Audit additionally spaces command/result transfers with 128 MSR reads to test timing sensitivity. This is a conservative machine-specific delay, not a calibrated timer or a discovered requirement to delay PIO data. |
| Motor spin-up | Three million IN/poll iterations | IBM requires at least 500 ms for 3.5-inch drives. The loop is specific to this 16/20 MHz 386 and far exceeds that minimum; not a portable calibrated timer. |
| End-of-track | Single-sector polling sets EOT=R; no TC pulse is supplied | This is intentionally not normal TC termination. ST0 abnormal + ST1 end-of-track is retained and accepted only for a complete 512-byte read without other errors. Read ID audit removes this mechanism entirely from the comparison. |
| Format trial | `4D head 02 12 6C F6`, 18 CHRN tuples | Matches IBM Format Track. Format result bytes 3..6 are reserved in IBM's definition. Side 1's zero-to-F6 readback proves actual writing; success status alone did not qualify side 0. No further formats occurred during this audit. |
| Physical cylinder | No seek was issued in the original reader | Side 1 reports C0; audit Sense Drive Status reports track zero for both heads. This supports the cylinder-zero assumption but is not an alignment test. |

## Independent live Read ID variant

`--audit-id` is restricted to Read ID; combining it with a sector read is rejected
by both host and assembler. It adds Sense Drive Status (`04 head`), uses Specify
`03 DF FE` (254 ms head load at 500 kbps), applies conservative command/result
spacing, and samples Status A throughout the result-wait loop. There is no media
write, seek, DMA setup or sector-data phase. A timeout resets the controller and
returns with motors off as before.

The newly instrumented reads used the replacement diskette already inserted.

| Observation | Head 0 | Head 1 |
| --- | --- | --- |
| Sense Drive Status ST3 | 30h | 34h |
| Track-zero flag, ST3 bit 4 | Set | Set |
| Status A immediately after Read ID command | 46h | 4Eh |
| Status A OR / AND during wait | 46h / 46h | CEh / 4Eh |
| Physical head-select bit, SRA bit 3 | Clear throughout | Set throughout |
| Command outcome | Bounded timeout, no result bytes | `04 00 00 00 01 0A 02`, valid C0/H1/R10/N2 |
| Index transitions observed during wait | 0 | 0 |
| Final MSR / motor enable | 80h / off | 80h / off |
| Fresh return probe | OK | OK |

See sibling `pc004-2026-11-30-floppy-audit-head0` and `...-head1` reports.
The `last_msr` field in those initial captures is the last get-routine MSR,
including timeout cleanup; it must not be interpreted as the original timeout
state. The host now names that field `last_get_msr` to avoid this ambiguity.

Sense Drive Status does not change the observed head line here (sense_sra=46h
for both); Read ID does. Capturing immediately after the command and throughout
execution was necessary to demonstrate physical head selection.

## Corrections and remaining uncertainty

- The old spin-up index sample could not prove rotation failure. IBM says drive
  selection gates all interface signals except motor enable. The new audit still
  sees no index transitions during head 0's extended wait. Head 1 can successfully
  identify a sector before an index edge, so its zero count is not inherently
  contradictory.
- Intel's Read ID missing-address-mark termination waits for two index pulses.
  A missing index indication can therefore explain a timeout instead of an MA
  result when no ID is found. It does **not** by itself explain why head 0 finds
  no ID while head 1 does. Index sensing/interface state remains an additional
  unresolved variable; "bad head 0" is not established.
- The normal sector reader's end-of-track status is abnormal termination with
  qualified data, not a clean normal-completion status. It cannot explain a
  failure reproduced with Read ID, which does not transfer sector data.
- No complete independent BIOS/DMA reader was run. Chip identity, physical
  timing, head alignment, media condition, interface circuitry and all BIOS
  asynchronous behavior have not been independently qualified.

Conclusion: command/head-selection mistakes and the sector PIO/TC mechanism are
substantially less likely explanations after this audit. The software has not
been universally proven correct; a physical head fault is also unproven. The
measured difference is real controller-visible behavior under the documented
Read ID sequence, including with deliberately conservative timing.

Twenty-three floppy emulator tests pass, including three new audit tests for
both head values and timeout recovery. No new media writes occurred, and BASIC
remained usable after both live audit calls.
