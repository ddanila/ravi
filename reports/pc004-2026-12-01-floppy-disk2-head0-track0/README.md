# PC004 replacement diskette: successful reads on both heads

Owner inserted another diskette, believed empty and possibly unformatted.
Only read-only operations were performed, using the existing BASIC receiver.

Both audited Read ID calls succeeded. Positioned contiguous reads of cylinder
zero sectors 1..18 succeeded on each head, 9,216 bytes per side (36 sectors total).
Head-zero result: `40 80 00 00 00 12 02`; head-one: `44 80 00 00 01 12 02`.
The ST1 end-of-track flag is expected for non-DMA reads terminated by EOT rather
than terminal count; neither read reported CRC or other media errors.

Both calls confirmed recalibration, seek to C0, restoration to C0, controller
idle/motors off, and a separately uploaded `OK` return probe. Scratch use and
settings are as documented in the preceding track-read recheck. This qualifies
only cylinder zero, not all tracks or long-term drive reliability.

The boot sector has OEM `MSDOS5.0`, signature 55AA, 512-byte sectors,
1 sector/cluster, 1 reserved sector, 2 FATs of 9 sectors each, 224 root entries,
2,880 total sectors, 18 sectors/track, and 2 heads: standard 1.44 MB FAT12.
Both FAT copies match. Root directory has one live directory,
`System Volume Information` (`SYSTEM~1`, cluster 2), followed by an end marker.
That directory contains an indexing metadata file (`INDEXE~1`, cluster 3,
76 bytes) and dot entries. No ordinary user files are listed in the root.
This does not establish that unused sectors contain no old data.

The successful head-zero full-track read shows the preceding diskette's
head-zero failures are not a persistent inability to read that side. Media
trouble or intermittent drive/connection behavior remain possible. No full
image was created during this replacement-diskette check.
