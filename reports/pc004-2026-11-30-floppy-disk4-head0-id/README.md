# PC004 fourth diskette: another batch, meaningful directory data

The owner supplied a fourth diskette from another batch, believed to contain
data. Independent known-good status was not established. We used only read
commands; no format or write was issued.

All operations addressed cylinder zero at 500 kbps. The Read ID checks used the
previously qualified audit variant with conservative timing and live signals.

| Operation | Outcome |
| --- | --- |
| Head 0 Read ID | `40 01 00 00 01 07 02`: missing ID address mark |
| Head 1 Read ID | `04 00 00 00 01 0A 02`: valid C0/H1/R10/N2 |
| Head 1 sector 10 | 512 zero bytes, no CRC/overrun errors |
| Head 1 sector 2 | 512 nonzero directory-like bytes, no CRC/overrun errors |

Head 0's audit observed six index transitions during execution; SRA OR/AND
C6h/42h confirms index changes with head-select bit clear. Head 1 observed two
execution transitions; OR/AND CEh/4Ah confirms head-select set. Sense Drive Status
was 30h/34h, including track zero. Failed head-0 result fields after ST0/ST1/ST2
are not interpreted as a valid sector identity.

C0/H1/R2 corresponds to LBA 19 **assuming the standard 18-sector, two-head 1.44 MB
FAT12 layout**. It is the usual first root-directory sector (1 reserved sector,
two 9-sector FATs). The actual boot sector is unavailable, so this is a layout
hypothesis, not validated BPB metadata. Nevertheless the bytes form a coherent
VFAT long-name sequence for `System Volume Information`, followed by short alias
`SYSTEM~1`, attribute 16h, first cluster 2 and size zero. The long-name checksum
matches the short alias. This is meaningful recovered content, not a zero-filled
scratch buffer or a filesystem claim inferred solely from the physical format.
No file contents or directory contents beyond this sector were recovered.

The directory-candidate sector SHA-256 is
`113a651fb7a05bc8b7115a23da9b6efc4c1bbb7fe6c7731783a5798f6adf6b74`.
Its bytes and parsed metadata are in sibling
`pc004-2026-11-30-floppy-disk4-root-candidate`. Other raw results are in this
directory and siblings ending `disk4-head1-id` and `disk4-head1-sector10`.
Both successful sector reads have the already-qualified non-DMA end-of-track
status, with all 512 bytes and no additional status errors.

All four operations ended with MSR 80h, motors off and fresh BASIC `OK` probes.
Existing qualified payloads were reused; no code changes or new tests were
necessary. This is now four diskettes with side-0 failure and successful side-1
reads, including media from a different batch and recognizable directory data.
That strengthens suspicion of the drive's side-0 path, without proving a specific
head/electronics/alignment fault. Observations remain limited to cylinder zero.
