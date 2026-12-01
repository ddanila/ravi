# PC004 floppy write audit against installed BIOS

The owner requested another software/documentation audit before more writes.
No media commands or writes were issued during this audit. Read-only serial
payloads captured F0000–FFFFF and E0000–E3FFF; both returned a fresh `OK` to
the existing BASIC receiver. ROM date is 03/30/87. Hashes are in result.json.
The live IVT's INT 13h points to F000:EC59, which jumps to E000:05D7.

## Findings

The probe is **not equivalent to the BIOS transfer path**. Hardware failure
cannot yet be isolated from those differences. No particular difference is
proven to cause the corrupt sectors.

| Item | Installed BIOS evidence (E000 segment) | Probe |
| --- | --- | --- |
| Transfer | 078E read loads AX=E646; 079A write loads AX=C54A. D71 programs DMA channel 2 via ports 0C/0B/04/81/05/0A. Modes 46/4A select disk-to-memory/memory-to-disk. | Non-DMA, CPU polls and transfers every byte. |
| Completion | DAC decrements byte count before programming DMA; 512 bytes gives 01FF. DMA supplies terminal count. DE0 uses the disk parameter table's EOT. | EOT is the requested last sector, no terminal count. ST0=40/ST1=80 is abnormal end-of-cylinder, accepted by current host predicate if no other error and 512 bytes transferred. |
| Commands | Read E6 (MT/MFM/SK), write C5 (MT/MFM). | Read 46, write 45, MFM with multitrack disabled. Appropriate for a bounded single-head operation; not an opcode mix-up. |
| Parameters | 1.44 MB table at 06E4: A1 02 25 02 12 1B FF 6C F6 0F 04 4F 00 02. Public DPT at F000:EFC7: AF 02 25 02 12 1B FF 6C F6 0F 08. | N=2, rate=500 kbps, gap=1B, DTL=FF agree. Specify uses slower stepping/head load and ND=1, rather than BIOS ND=0. |
| Command/result pacing | 1037 checks RQM/DIO, writes command byte, then calls 01F9 with CX=3. 1131 applies the same delay after result reads. 01F9 watches transitions of port 61 bit 4. | Normal put/get only poll RQM/DIO. Prior Read ID audit added delay, but boot writer does not. This delay must not be added indiscriminately to PIO execution bytes, which have a tight deadline. |
| Settling | FF3 uses table offset 9 and INT 15h/AH=86, with a timed fallback; 1063 invokes it after positioning. | Conservative polling waits, recalibration and long head-load time. Not measured against BIOS timing. |
| Error decoding | E30 shifts ST1 bit 7 into carry and reports BIOS error 04. | Host calls EOT-only status `write_controller_success`, although installation additionally requires exact CRC-clean readback. That field name overstates this evidence. |

The source's head/unit byte, CHRN, staging address, data direction, and write
opcode were checked. RAM staging was verified before the historical writes.
No obvious address/register-clobber bug was found in the byte-transfer loop.
CPU-emulator tests do not model magnetic recording, true controller timing,
DMA terminal count, or all controller states and therefore cannot exclude
these problems.

## Primary documentation

- [IBM Common Interfaces Technical Reference](https://www.ardent-tool.com/docs/pdf/84F9735_PS2_Hardware_Interface_Technical_Reference_Common_Interfaces_Oct90.pdf),
  Diskette chapter, printed pp. 11–15, 26, 28–31: commands, timing, write encoding,
  status. Local extracted copy /tmp/pc004-interface.txt was inspected.
- [Intel 8272A datasheet](https://www.threedee.com/jcm/terak/docs/Intel%208272A%20Floppy%20Controller.pdf),
  printed pp. 4–5 and 8–9: polling is permitted, non-DMA still requires the
  system to supply TC, and MFM write bytes have a roughly 15-microsecond service
  deadline. No overrun bit was reported in these write results.
- [Intel iSBX 218 hardware reference, Appendix B](https://www.bitsavers.org/pdf/intel/iSBX/145911-001_iSBX_218_Flexible_Diskette_Controller_Hardware_Reference_Aug83.pdf#page=67):
  explicitly cautions against using EOT alone as execution termination. This
  is family-level evidence, not identification of PC004's exact controller IC.
  Appendix text was available through web search; direct PDF fetch failed.

## Fourth diskette evidence and next experiment

The initial boot sector was CRC-clean and backed up. One write was attempted;
its controller result was 40 80 00 00 00 01 02, with 512 bytes transferred.
Three readbacks failed: missing address mark, data CRC error, missing address
mark. The CRC-failed candidate contains the new RAVI signature, establishing
that at least some data changed; it is not a valid recovered sector. Only 96
of its 512 bytes match the intended image. The boot sector is unverified.

The clean next comparison is a bounded **read using DMA/terminal count**,
following this ROM's setup and preserving the receiver and DMA state. After
that reader is qualified, use the same path for a single-sector write and exact
readback. Alternatively, a bounded BIOS wrapper must account for BIOS data,
IRQ/timer state, and recovery before calling INT 13h. An unguarded BIOS call
is not yet qualified. Retrying the identical PIO writer would not settle this
software-versus-hardware question.

No additional write retry or BIOS disk call was made in this audit. The original
boot-sector backups remain available, and no computer reset occurred.

## Subsequent authorized DMA experiments

After the owner requested continuation, the DMA path was implemented and
qualified with CPU/controller-model tests. Head 1 read a complete sector with
normal status and terminal count. Head 0's previously damaged sector initially
still failed. Two DMA writes of the saved loader then each completed normally;
the third readback after the second write was CRC-clean and byte-for-byte exact.
See `../pc004-2026-12-01-floppy-disk4-dma-retry/result.json` and its `read-2-3`
capture. Earlier DMA readbacks still had CRC errors. This proves an exact loader
sector was recovered after a write, but does not establish that DMA alone cured
the problem or that boot/read reliability is good.

The new installer uses DMA/TC and accepts only normal write completion, followed
by exact clean readback. The optional `run_floppy_format.py --dma` variant was
implemented and emulator-tested, but was not run: successful loader readback
made formatting unnecessary. Fifty-four floppy tests pass, including DMA
read/write/format bounds, refusal, timeout and register restoration. Model tests
do not establish magnetic-media reliability. DMA channel 2 address/count/mode
were restored and read back after every live transfer; it is left masked.
