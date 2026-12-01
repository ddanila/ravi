# IBM setup, BIOS and formatter cross-check

Offline audit, 2026-12-01. No connection to PC004, drive commands, configuration
changes or formatting were performed. This extends the
[firmware inspection](../pc004-2026-11-30-esdi-firmware-inspection/README.md)
and checks the newer [diskette-loader observations](../pc004-2026-12-01-esdi-loader-status/README.md).

## Result

The examined IBM software does not reveal a missing geometry-setting or special
unlock command that would explain our persistent device error 16h. There is one
important comparison still missing: a correctly configured cold boot that lets
IBM's adapter BIOS initialize the disk, followed by read-only BIOS queries.
That is a worthwhile experiment, not an established fix. The adapter can also be
operated through its documented registers without its BIOS installed.

The December 1 capture has POS2/POS3 = 14/27, BDA hard-disk count zero, and the
recorded INT 13h vector remains F000:EC59. The captured system BIOS stub there
jumps to E000:05D7; the associated ROM audit identifies the floppy path. Thus
these captures do not demonstrate a successfully installed ESDI BIOS service.
They do not establish whether configuration, an unsuccessful POST attempt, or
another startup condition left the adapter disabled. Temporarily enabling the
card for raw commands does not execute its option-ROM initialization.

## Images and reproducibility

Primary IBM software was obtained from the preservation archive:

- [Model 70/80 reference disk image](https://www.ardent-tool.com/disks/rf7080a.zip):
  extracted `@DDFF.ADF`, `CDDFF.ADF`, `ESDI.DGS`, `LLFORMAT.COM`, and `SC.EXE`.
- Adapter BIOS [90X8969](https://www.ardent-tool.com/storage/90X8969.zip) and
  [90X8970](https://www.ardent-tool.com/storage/90X8970.zip).
- Adapter microcode [0004](https://www.ardent-tool.com/storage/15F6587.zip) and
  [0007](https://www.ardent-tool.com/storage/04G3759.zip).
- [IBM ESDI Fixed Disk Drive Adapter/A Technical Reference](https://www.ardent-tool.com/docs/pdf/ibm_esdi_trm.pdf).
- Actual machine system BIOS: [existing dump and audit](../pc004-2026-12-01-floppy-bios-audit/README.md).

[evidence.json](evidence.json) identifies the extracted files by SHA-256 and
contains selected, instruction-aligned 8086 disassembly. It can be regenerated
with Python 3 and NASM's `ndisasm`:

```sh
python3 reports/pc004-2026-12-01-esdi-setup-audit/reproduce.py build/esdi-audit > /tmp/esdi-setup-evidence.json
cmp reports/pc004-2026-12-01-esdi-setup-audit/evidence.json /tmp/esdi-setup-evidence.json
python3 tools/ps2_basic/inspect_esdi_firmware.py --rom-directory build/esdi-audit --bios-directory build/esdi-audit --diagnostic build/esdi-audit/disk-files/ESDI.DGS --output /tmp/esdi-firmware-recheck.json
```

Unpack ROMs into the cache root, the reference image as
`rf7080a/rf7080a.img`, and its files into `disk-files/`. Downloads remain in the
ignored build directory. The extraction script records identities; it is not a
general semantic verifier. Compare its manifest with the committed evidence.
The existing firmware inspection's byte assertions passed again.

Interleave 90X8970 as even bytes and 90X8969 as odd bytes. The resulting 32 KiB
archive starts with 55 AA 10 (an 8 KiB declared option ROM). BIOS offsets below
are offsets in that interleaved image. CDDFF offsets below are relative to its
MZ load image, excluding the 512-byte header; the evidence labels its file
offsets instead. LLFORMAT offsets are file offsets (COM runtime offsets add
100h). Data tables must not be interpreted as executable instructions.

## What the IBM code actually does

### Configuration diskette

`@DDFF.ADF` defines primary ports 3510h–3517h, IRQ14, DMA arbitration, burst,
fairness and ROM mapping. It has no user-entered cylinder/head geometry.
`CDDFF.ADF` is executable configuration code, not just another text ADF.

Its inspected paths allocate a 16 KiB ROM resource through setup callbacks,
update POS3's ROM-address bits (0241h/0246h), and enable/disable ROM decoding
(039Eh and 02D9h paths). Its direct I/O at 0156h–017Ah uses planar setup ports
94h/100h/101h; the BIOS call at 0446h is INT 15h AH=C0h, for system information.
The model/resource checks include other adapter IDs. No direct ESDI command-port
I/O or INT 13h drive initialization was found in this module. This is not a claim
that every path in the much larger SC.EXE was exhaustively audited.

### Adapter BIOS

The option-ROM startup installs its disk/IRQ services, enables the interrupt
routing, obtains adapter POS information, resets and tests the adapter, then
attempts drive operations and updates the detected disk count. The raw probe
bypasses this host BIOS setup. Relevant INT 13h dispatch targets are:

| BIOS operation | Code offset | Observed implementation |
| --- | --- | --- |
| AH=09, initialize drive parameters | 05A2h | Clears AH and returns success; no controller command |
| AH=11, recalibrate | 06CFh | Sets cylinder/head zero, sector one, then uses ordinary seek command 4605h |
| AH=0D, alternate reset | 054Dh | Pulses adapter hardware reset through BCR |
| AX=1C0A, device configuration | 0760h | Issues controller command 0609h |
| AX=1C06, adapter wrap | startup/test path | Allows diagnostic 1Eh, as already established in the earlier audit |

AH=09 therefore cannot supply missing drive geometry in this BIOS. AH=11 is not
a separate ESDI startup mechanism beyond the seek/reset operations already
investigated. Archive BIOS behavior is evidence about IBM's implementation;
we have not established that PC004's physical adapter contains this exact BIOS
revision.

### Command timing comparison

At 08A6h–08EDh the BIOS enables adapter IRQ output, waits for Busy to clear,
sends command attention, then checks Busy is asserted and CIR-full is clear
before **each** command word. The information-query payload sends the first
word immediately after attention and polls CIR-full before the second word.

IBM's command-processing flowchart explicitly permits that immediate first
word (Technical Reference PDF page 13, visually checked). The extra BIOS Busy
checks would improve fault detection, but this comparison does not demonstrate
that our submission order is invalid. The adapter has returned well-formed
command failure blocks repeatedly, rather than merely timing out accepting
commands. IRQ-output enable controls the external interrupt request; polling
the status register does not require installing an IRQ handler.

The BIOS hardware-reset pulse is also much shorter than our conservative hold.
Reset timing is a difference worth controlling in a future comparison, not a
proven cause: reset completion EA/0100 and the same drive error have already
been captured after several reset/startup paths. Reset completion alone does
not establish that a drive has completed initialization.

### Low-level formatter

At file ECEAh, `LLFORMAT.COM` calls INT 13h AH=08h to obtain geometry and exits
on carry. At ED06h it calls AX=1C0Ah to obtain device configuration and again
exits on carry. Formatting calls AH=1Ah occur in the separate routine starting
ED42h, using CL=14h and CL=1Ch.

The commonly discussed modification of these format flags to set bit zero
means **ignore the primary defect map**, as defined by IBM's Format Unit
command. It does not mean ignore missing drive configuration. Our error 16h
is distinct from a primary-defect-map error. There is no evidence that patching
this formatter would repair it; formatting would also write to the disk.
No formatter was executed or patched.

## Why error 16h still matters

The IBM error table calls 16h “No Device Configuration Information (Error
Reading Information).” The microcode's initialization first checks drive
Command Complete, then requests serial ESDI configuration (3100h, 3300h,
3600h, 3000h, 3700h, 3800h, 3500h). It records configuration validity in cached
state. The host configuration handler rejects invalid state with 16h before
proceeding to the later media-related work. This is configuration obtained from
the drive interface, not simply missing CMOS CHS values or a DOS partition.

The latest device-0 failure block remains `0709 0C00 1816 0141 0000 0000 C3C4`:
Ready and Selected asserted, Command Complete clear. A snapshot cannot prove
that Command Complete never changes. It also cannot distinguish drive startup,
interface cable/contact failure or an adapter input fault. The two microcode
revisions have the same relevant configuration gate; the newer revision's
acknowledgment-timeout delay does not establish a firmware cure.

Later adapter SRAM/DMA tests passed, superseding the earlier report's initial
lack of that coverage. Adapter wrap diagnostic 1Eh is accepted by IBM's tests
but is not proof of a fully healthy adapter. Neither result proves the external
drive handshake works.

## Recorded drive identification

The earlier [drive-identification notes](../../tools/ps2_basic/README.md#tentative-drive-identification-and-post-read-status)
record the owner's likely identification as **IBM 90X8528, Type 0667**. The
initial version of this audit overlooked that entry when discussing the missing
exact model. This is the working identification for further research; the older
notes explicitly mark it tentative because the label was not clearly visible.
The inventory at commit `70acb20` still records model/capacity as unconfirmed,
and indexes the HDD photograph `PXL_20261126_120332854.jpg`. The ravi notes record
visible barcode `B1AC3175810`. Thus an identification was recorded, although
label verification and existing jumper settings remain unresolved.

## Next discriminating work on the machine

1. Use IBM 90X8528 / Type 0667 as the recorded working identification; verify
   its exact variant and existing jumper settings before applying settings.
   Do not prescribe drive-select or remote-start jumpers from a different
   model's manual.
2. Preserve current setup, then compare a normal reference-disk configuration
   and cold boot with the ESDI card and ROM enabled. Record POST messages, POS,
   BDA disk count and INT 13h/76h vectors. If the adapter BIOS installs, capture
   read-only AH=08h and AX=1C0Ah results. This is a proposed future experiment;
   no setup changes were made during this audit.
3. If error 16h persists, observe Command Complete through startup and check the
   drive interface path. The earlier report identifies the relevant connector
   signals. Use the actual drive's documentation before interpreting jumpers or
   probing pins. Software snapshots alone cannot assign the fault to the drive.

No probe implementation was changed: the offline comparison found useful
additional diagnostics but no demonstrated protocol defect requiring a fix.
