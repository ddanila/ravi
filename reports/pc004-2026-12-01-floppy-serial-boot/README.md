# PC004 serial boot sector: prepared, physical installation unsuccessful

The owner requested a diskette that starts the serial loader without retyping
ROM BASIC. The boot receiver and installer were implemented and CPU-tested.
The attempted physical installation on the second diskette was **not verified**.
Do not boot from this disk expecting the receiver to work.

## Physical results

The fresh preimage read succeeded with CRC and matched the previously captured
boot sector exactly. `original-boot.bin` is the original 512-byte backup. The
new receiver was staged at 20000h and all 512 RAM bytes echoed and compared
before issuing a single non-DMA Write Data to C0/H0/R1. No format was issued.
The writer returned `40 80 00 00 00 01 02`, 512 bytes supplied, verified return
to track zero and a separate OK probe. End-of-track is expected without TC.

Both subsequent boot-sector reads returned 512 candidate bytes but
`40 20 20 00 00 01 02` (data CRC error). The bytes differed from the intended
receiver and between readbacks. Thus controller write completion did not prove
a successful physical write. A read of C0/H1/R1 succeeded and still contained
its original zeros.

One explicit recovery attempt staged and wrote the saved original boot sector
using the same restricted writer. It also reported completion, but its readback
failed CRC and did not match the backup. See `restore/result.json`. Restoration
was **not verified**, and the disk's boot sector is currently unreliable.
No further writes were attempted. All calls ended with motors off and BASIC OK.
The user then proposed another diskette.

The cause remains unresolved: media, drive, cabling, and an unrecognized
controller/program interaction have not been distinguished. The exact command
bytes, staged data echo, bounded CPU-level port simulation, and Intel 8272A
Write Data documentation were checked. These checks do not certify hardware
write timing or eliminate every possible software issue.

## Prepared artifacts

- `floppy_boot.asm.bin`: 512-byte bootable receiver, 9600 8N1, legacy 1024-byte
  RAM echo plus G/far-call protocol. Display: `RAVI COM1 9600 ready`.
- `original-boot.bin`: original sector before any write, for later restoration
  using a working write path.
- `ravi-serial-1440.img`: **constructed boot image, not a full disk dump**.
  Starts with the previously captured 36 sectors, replaces sector zero with
  the receiver, and zero-fills the remaining unallocated space. The saved FAT
  has only clusters 2 and 3 allocated, both wholly within the captured region;
  its directory and indexing metadata file are retained. The physical disk's
  original unused-sector contents were not captured.
- Raw payloads, writer status, map snapshots and failed readback candidates are
  retained to distinguish a prepared artifact from a successful installation.

BPB/extended BPB bytes 11..61 are unchanged. The OEM field carries the PS/2
reference marker 20 33 79 at offsets 8..10, checked against Bob Eager's
[REFSTAMP utility](https://ps-2.kev009.com/tavi/ps2pages/refstamp.html).
Downloaded original COM compares boot-buffer address 04A4h with three bytes at
02A4h; the buffer begins at 049Ch, establishing offset 8. This allows utility
booting through configuration errors; the receiver itself does not configure
CMOS or replace IBM reference utilities.

CPU tests cover both BIOS entry segment conventions, consecutive uploads,
BPB preservation, staging bounds, and writer recovery. There has been no
physical boot test. The existing live ROM BASIC receiver remains available.
