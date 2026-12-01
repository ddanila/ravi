# Reference Diskette with the firmware-backed Adapter/A

86Box fork commit `6f2aa72d9` ran IBM Reference Diskette 1.12 in a Model 80
Type 1 with fresh NVRAM and an empty disposable ESDI disk image. Automatic
configuration completed and the adapter BIOS installed successfully on reboot.
The earlier rehearsal reached POST error 10482. The corrected device exposes
live POS bytes to the MCU, implements the wrap lines, and keeps Busy asserted
through the final command-word read.

The diagnostic COM program verified one BIOS disk, IRQ14 handler
`DC00:09F4`, configured POS bytes `55 17`, microcode revision `0004`, and
the firmware's six-word geometry result. The final interpreter message is
expected because this test replaces COMMAND.COM with the diagnostic on a
copy of the floppy. The original reference image's hash was unchanged.

```sh
PYTHONPATH=src python3 tools/ps2_basic/rehearse_esdi_reference.py --firmware \
  --emulator build/esdi-86box/src/86Box --roms build/ps2-env/roms \
  --reference-image build/esdi-audit/rf7080a/rf7080a.img \
  --output build/esdi-reference-mcu-reproduction
```

A separate MCA smoke test verified the firmware's adapter wrap with no
drive attached, both live POS settings, buffer DMA, healthy geometry, and
the missing Command Complete failure. The firmware-backed media code
still uses a synthetic defect map. This run covers reference configuration
and BIOS installation. IBM low-level formatting and hard-disk boot remain
to be verified.

## MCU track format trace

On fork commit `f5362ff89`, Format Prepare (`0617 55AA`) succeeds and
Format Unit (`0616 0000`) passes both defect-map readers. At ROM address
`1653h`, the MCU starts a diagnostic track write in physical cylinder 579.
It sets register `407Ah` to `20h`, starts the sequencer with `4078h=16h`
and `4079h=17h`, and streams five-byte headers through `40E1h–40E5h`.
The 35 diagnostic records have consecutive addresses 0 through 34 and
area byte `10h`. The control byte is `40h` on the first record, zero on
the intervening records, and `80h` on the last record.

In an instrumented experiment, exposing status `40h` for each written
header, with one `10h` read between headers to let the previous operation
drain, advanced the MCU through all 35 records. Writing `1Fh` to `4078h`
takes the sequence to the final `10h` status. With provisional diagnostic
read data the MCU then cleared carry at `2DB0h` and entered the user-media
loop at `2DF6h`. The first user-media header at cylinder zero was all
`FFh`, followed by ASIC error `84h` and repeated retries. The experiment
only drove the handshake and used zero-filled diagnostic reads. The
persistent image still needs a track-write implementation and correct
user-media headers before this supports low-level formatting.

## Whole-image format coverage

The format engine in `c7fee5fc7` can reach a terminal status with
`ISR=08h` and status words `0716 080C 1900 0000 0000 0000 0000`.
An MCU trace at `2E1Ch` measured the firmware's next RBA as `00004F29h`
against its minimum of `00020000h`. The actual count is exactly 579
times 35, leaving most of the seven-head volume untouched. The terminal
warning therefore cannot establish a full format.

The user format loop saves the next RBA at `2EEFh`, restores the
current track RBA for verify at `2F03h`, and returns to the outer loop
through `2F42h`. For the first user tracks the observed saved addresses
were `23h`, `46h`, and `69h`. A probe that advanced the `407Eh`
head readback after the last verified sector still produced the same
short format and warning. Markers at RBA 0, 35, 245, and 2450 cleared,
while markers at 24500, 122500, and 141311 remained. The next comparison
is between the head changes inside the verify routine (`130Ah`) and
the outer track loop's head decision (`2F39h`), including ASIC
track-end status in `4053h`.

## Successful Format Unit trace and clean-build regression

On fork commit `733d359f3` with temporary MCU tracing, native Format
Unit returned `ISR=01h` and `0716 0100 1900 0000 0000 0000 0000`.
Seeded RBAs 0, 35, 245, 2450, 24500, 122500, 131071, and 131432
were all cleared. RBA 141311 kept its marker. The observed end of
the cleared interval matches 579 user cylinders of 227 sectors
after spare sectors. This establishes a successful direct MCA run.
It does not establish an IBM LLFORMAT run or full contiguous coverage.

The clean build and a build with coarse tracing alone both stalled
with Busy set and the contiguous allocated image extent ending
at 58808 sectors. The coarse trace was still cycling through the
firmware's track preparation and defect-list code at physical
cylinder 259, with last verified RBA `E5A9h`. Adding detailed
logging of the header sequencer at that cylinder made the run pass.
The instrumentation sensitivity remains unresolved.

The clean `733d359f3` build reran IBM Reference Diskette 1.12
configuration and the read-only BIOS geometry query successfully.
The original reference image's SHA-256 remained unchanged.

## Repeatable direct format on disk-backed storage

The clean fork build at `733d359f3` returned success in two further
runs on disk-backed storage. The maintained probe checks the firmware
status and reopens the image after VM shutdown to verify the cleared
sectors and the untouched guard. Its temporary VM lives alongside the
log because a separate 63 MiB image copy into this host's `/tmp`
failed with a disk quota error. This is a plausible explanation for
the earlier stall. The probe also pins the emulator's random seed.

```sh
PYTHONPATH=src python3 tools/ps2_basic/rehearse_esdi_mca_reset.py \
  --emulator build/esdi-86box/src/86Box --roms build/ps2-env/roms \
  --log build/esdi-mca-smoke/format-regression-disk.log --format-unit
```

## DOS boot from the firmware-backed HDD

The Model 80 booted MS-DOS to `C>` and answered `VER` with
`MS-DOS Version 6.22` on 86Box fork commit `76b0af4a0`.
The floppy drive was empty. The fixture used a disposable copy of
`msdos/out/compat-freeze-base.img`, padded to 583 × 7 × 35 sectors,
with the configured Reference Diskette VM's NVRAM. The copy used
a CHS MBR that selects drive `80h`, partition-start CHS 0/1/32
for RBA 63, and a FAT BPB matching the BIOS's 64-head, 32-sector
translation. The existing EDD-only test MBR was unsuitable for this BIOS.
The DOS fixture reported missing HIMEM and EMM386 paths from CONFIG.SYS
and continued to the command interpreter.

Before the fix, the BIOS was waiting at `DC00:09E3` after submitting
Read Data `4601 0079 0238 0000`. The MCU had staged 32 of 121 sectors
and was waiting for its buffer DMA acknowledgement. The new DMA
implementation drains and acknowledges each full 16 KiB buffer and
the partial final buffer. Direct MCA reads of 33, 64, 121, and 128
sectors matched the seeded data byte for byte.

## IBM Reference Diskette formatter and diagnostic entry points

On fork commit `76b0af4a0`, the unmodified Reference Diskette 1.12
booted with the configured Model 80 NVRAM. Ctrl+A at the Main Menu
opened the Advanced Diagnostic Menu. Option 2, Format fixed disk,
opened IBM's formatter. On a writable disposable image the answers
were Y to the erase confirmation, N to the stop question, and Y to
the final confirmation. The program reported that a necessary
system area was unreadable and suggested factory preparation.
The result was the same with a blank sector zero. An instrumented
replay showed Get Device Configuration commands but no Format
Prepare or Format Unit command at the adapter interface. All
seeded marker sectors survived.

Option 1 in the Advanced Diagnostic Menu loaded System Checkout
and counted one ESDI fixed disk. Running the complete installed
device list once stopped at System Unit, type `F800`, slot 0,
with error `00013400`. The ESDI-specific tests still need an
isolated run. Controller-level Format Unit success remains
separate evidence from the IBM formatter's preflight failure.

## Zero Defect preflight and isolated IBM disk test

Tracing LLFORMAT showed successful INT 13h `0800h` and `1C0Ah`
returns with carry clear. Execution stopped at the formatter's
`FF18h` warning before its first `1A00h` call. The firmware derives
Get Device Configuration's Zero Defect flag from bit 0 of secondary
map byte 5. Fork commit `ec7849ee4` sets that bit in the synthetic
empty map. The original controller firmware now reports status word
`000Ch` instead of `0004h` for the healthy disk.

With this change, the unmodified Reference Diskette formatter passed
preflight, displayed phase 1 through cylinder 578 with zero defective
sectors, and cleared seeded sectors 0, 24500, and 131432. It then
reported an unreadable or invalid manufacturer's defect configuration
area. The formatter's final success remains unverified.

An isolated System Checkout run removed all other devices from the
test selection and confirmed the remaining 72 MB ESDI disk. It passed
through the controller wrap test and then reported ESDI Read Write
Test error `01046310`. The command trace showed Run Diagnostic Test
`0612h` with selectors 4 and 3, each followed by Get Diagnostic
Status Block `0614h`.

## Secondary-map track formatting

The baseline LLFORMAT trace repeated the firmware track-building loop
on cylinder 580 after its last user-cylinder progress interrupt.
Fork commit `d4ab6ca50` adds reserved area `20h` track formatting
and writes the firmware's secondary defect sectors from its buffer
to the reserved image area. LLFORMAT now reaches terminal interrupt
`0Eh`, but still displays the manufacturer defect-area error.

With the same change, a direct Format Unit with the Update Secondary
Map modifier (`0616 0400`) returned `ISR=01h` and status
`0716 0100 1900 0000 0000 0000 0000`. The user-area markers cleared
through RBA 131432 and the guard at RBA 141311 survived. The MCU trace
passed the secondary-map copy writes and returned with carry clear at
`2E45h`. LLFORMAT's first command uses `1400h`, which also requests
periodic interrupts. Its error still needs to be traced at the
terminal status block. The board continues to synthesize map reads.

## LLFORMAT's second pass

The terminal command trace corrected the earlier sequencing diagnosis.
LLFORMAT completed `0616 1400`, then issued a new Format Prepare and
`0616 1C00` for extended surface analysis. The second command returned
`0716 0E09 0000 0000 0000 0000 0000`.

The first-pass image contained eight `SEC` headers and 120 `MORE`
continuation blocks with valid checksums. Fork commit `496e4e47f`
allows the MCU to reread those sectors. A cold configuration probe
with a saved header reported 18 spares per cylinder and 131072 RBAs,
as opposed to 141312 RBAs for the factory-empty fixture.

The second pass initially read `4Fh` where the ROM expected the
first byte of `MORE`, `4Dh`. The transfer had placed the block one
byte before the expected buffer offset after the previous format.
Sector alignment at `591b999bc` moves the formatter past this failure.
The Reference Diskette displayed phase 2 and advanced beyond cylinder
zero. Terminal success for the extended surface analysis is pending.

## Diagnostic ECC injection

Run Diagnostic Test selector 3 writes a pseudorandom sector in the
reserved diagnostic cylinder, then rereads it and uses register
`408Dh` to suppress new ECC during an intentional data change.
The first ordinary write began `96 07 3C 45`. Before fork commit
`18db69432`, the ECC-disabled write started at buffer offset 1 and
changed all 512 bytes relative to the stored sector. With the
sector-aligned write it begins `69 07 3C 45`, and the only difference
is XOR `FFh` at offset zero. The ROM still returns status `1905h`
because the media read path does not yet deliver the resulting ECC
syndrome to the correction sequencer.

## Firmware ECC correction

Fork commit `c949baac9` computes the diagnostic sector check value from
the image data. It retains the previous value when firmware disables
ECC generation, and supplies the resulting syndrome again on each
firmware retry. A separate ROM-level experiment confirmed that
syndrome `C023B841h` corrects XOR `FFh` at byte zero in the controller
buffer. The adapter's reverse polynomial and syndrome register view
let the IBM ROM perform the correction.

The clean build passed Run Diagnostic Test and Get Diagnostic Status
Block for selectors 4 and 3. Selector 3 reported four ECC corrections.
The standalone ECC vectors and board POST passed. From the Reference
Diskette, isolated ESDI System Checkout advanced through Controller
Wrap, Seek, and Read Write into Read Verify. This ECC metadata is
currently held for reserved diagnostic sectors in the running adapter.

The isolated IBM Reference Diskette run subsequently displayed
`Completed testing` for `1 ESDI Fixed Disk(s)` after Read Verify,
with no diagnostic error. The unrelated Model 80 system-board
test was excluded from that run.

## LLFORMAT completion and surface-write fidelity

The long unmodified Reference Diskette run reached the final drive
parameter screen after phase 3, cylinder 578. IBM reported 579 tracks
with 7 heads, 35 sectors per track, and zero sectors marked bad. The
disposable image's markers at RBAs 0, 24500, and 131432 cleared, and
its secondary-map headers had valid checksums.

A separate ASIC trace identified a fidelity gap in that run. The MCU
programmed extended surface analysis patterns `44h`, `22h`, `11h`,
and `88h` into `40ECh/40EDh`. The board had been treating those
transfers as reads. Fork commit `578e823bf` writes the selected
pattern to the addressed sector before the firmware's verification
read. The `--format-surface-pattern` regression observed an entire
512-byte `88h` sector at RBA 0. The full LLFORMAT rerun also wrote
`88h` across sampled cylinders behind the live phase 2 progress
screen. Phase 3 reached cylinder 578 and displayed the final drive
parameters with zero sectors marked bad. All 72,629,760 bytes in the
579-cylinder user area were zero afterward, including the three seeded
markers. In the reserved area, all eight `SEC` headers and 120 `MORE`
continuation blocks remained present with valid checksums.

## Verification on fork commit `578e823bf`

The Model 80 Type 1 booted IBM Reference Diskette 1.12 with fresh
NVRAM, completed automatic configuration, and returned one disk from
the BIOS probe after reboot. The Reference Diskette image checksum was
unchanged. Isolated IBM System Checkout passed Controller Wrap, Seek,
Read Write, and Read Verify and displayed `Completed testing` for one
ESDI fixed disk.

With the floppy removed, a DOS 6.22 disk image reached the `C>`
prompt and returned `MS-DOS Version 6.22` from `VER`. This image
lacked the optional memory drivers referenced by its CONFIG.SYS, so
DOS loaded low.

The `--config-fault` rehearsal withheld drive Command Complete during
initialization. Original adapter firmware returned ISR `0Ch` and
`0709 0C00 1816 0141 0000 0000 C3C4` for Get Device Configuration,
matching the full [PC004 device 0 failure block](../pc004-2026-12-01-esdi-loader-status/README.md).
The injected condition reproduces the observed result in the emulator.
