# PC004 authorized format trial: cylinder zero only

The owner authorized formatting the inserted 1.44 MB diskette. We attempted
only cylinder 0 on both sides, stopping before a full-disk format because side 0
failed readback. **This is not a completed FAT12 format.** No FAT, directory or
boot sector was installed. Formatting changed the first cylinder's contents.
The user then requested trying another diskette; no further media command was
issued after the outstanding side-1 read completed.

| Operation | Controller result | Interpretation |
| --- | --- | --- |
| Format C0/H0 | `00 00 00 00 04 12 02`, 72 ID bytes sent | Format command reported success |
| Read C0/H0/R1 | `40 01 00 00 00 01 02`, zero data bytes | Missing ID address mark; verification failed |
| Format C0/H1 | `04 00 00 00 04 12 02`, 72 ID bytes sent | Format command reported success |
| Read C0/H1/R5 | `44 80 00 00 01 05 02`, 512 data bytes | All bytes F6h, matching the new format fill |

Reports are in this directory and sibling `floppy-format-c0-h0-readback`,
`floppy-format-c0-h1`, and `floppy-format-c0-h1-readback`, each with the prefix
`pc004-2026-11-30-`. All four calls ended with MSR 80h, motors off, and a fresh
BASIC `OK` probe. The successful F6 sector SHA-256 is
`f5a37585c4b78e594ad30d57bdc0675b7419a94fa0963d18fc4d8150fe181c99`.
Before formatting, this same side-1 sector contained zeros. The change confirms
actual writing and subsequent reading on that side. It does not establish the
cause of side 0's failure: media and the side-0 drive path remain candidates.

Format result bytes 3..6 are reserved in IBM's command definition; do not decode
the returned 04h in that area as a requested head number. The command selected
head 0 or 1 explicitly, and the 18 CHRN tuples encoded that same head, cylinder
zero, sector numbers 1..18 and N=2.

The bounded format payload sends `4D (head*4) 02 12 6C F6`, using non-DMA mode
and 72 identifier bytes. It refuses non-idle controllers, running motors, or a
clear track-zero indication (the signal itself is active-low). It cannot seek or
format other cylinders. Timeout resets the controller and stops motors; success
also stops motors. CPU state is restored and pending IRQ6 may reach the existing
BIOS handler after return, as in the qualified read payload. Rate/Specify settings
are volatile and not restored to unknown prior values. No DMA is programmed.

The saved payload.bin files are the actual executed versions. A subsequent
source cleanup removed an unused scratch-buffer clear and unreachable read-ID
branches. The final source uses only payload state and its stack; eight emulator
tests verify exact command/CHRN streams, both heads, write protection, controller
timeout/reset, busy and nonzero-track refusal, UART timeout, and excess data
request abort. Together with the existing read/snapshot tests, 20 tests pass.
No additional live format was performed merely to test this cleanup.

Reference: IBM [Hardware Interface Technical Reference](https://www.ardent-tool.com/docs/pdf/84F9735_PS2_Hardware_Interface_Technical_Reference_Common_Interfaces_Oct90.pdf),
Diskette Drive Controller, Format Track command and status register definitions.
