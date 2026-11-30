# PC004 replacement diskette: side-specific read failures persist

The owner replaced the diskette and authorized continuing. All operations on
this replacement were read-only. The user additionally authorized three retries;
we performed exactly three side-0 retries after the initial comparison, followed
by a side-1 sector read as a control. No format or media write was issued.

All operations used cylinder zero, 500 kbps MFM. Report directories below share
the prefix `pc004-2026-11-30-floppy-disk2-`.

| Suffix | Operation | Outcome |
| --- | --- | --- |
| boot-sector | Head 0, sector 1 read | Bounded timeout, zero result/data bytes |
| head1-id | Head 1 Read ID | `04 00 00 00 01 09 02`: valid C0/H1/R9/N2 |
| boot-retry1 | Head 0, sector 1 read | Bounded timeout, zero result/data bytes |
| head0-retry2 | Head 0 Read ID | Bounded timeout, zero result bytes |
| head0-retry3 | Head 0 Read ID | Bounded timeout, zero result bytes |
| head1-sector9 | Head 1, sector 9 read | 512 zero bytes, `44 80 00 00 01 09 02` |

The side-1 sector read completed with the qualified end-of-track status for this
non-DMA polling reader, with no CRC/overrun or other media errors. Its SHA-256 is
`076a27c79e5ace2a3d47f9dd2e83e4ff6ea8872b3c2218f66c92b89b55f36560`.
Failed side-0 candidates are initialized scratch buffers, not recovered sectors.
The seven zero result bytes in timeout reports are also placeholders: result_count
is zero, so they do not describe successful controller completion.

All six calls ended with MSR 80h, motor-enable bits clear, and a separate fresh
BASIC `OK` probe. Timeouts used the previously qualified reset cleanup. No user
retyping or machine reset was required. Existing binaries were reused; there
were no implementation changes or new tests needed for these runs.

All spin-up sampling windows recorded zero index transitions, including the two
successful side-1 operations. Sampling takes place before the read command and
is not a continuous trace of command execution. Consequently zero here must not
be equated with proof of no rotation or of an unseated disk. The user heard the
latch operate but was unsure about spin. The original diskette had shown 96–98
transitions in analogous windows; the reason for the difference is unresolved.

On the first diskette side 0 returned missing-address-mark errors, including
after an authorized cylinder-zero format, while side 1 read and wrote correctly.
On this second diskette side 0 times out while side 1 reads. This repeated
asymmetry makes the drive's side-0 path a stronger suspect than a single defective
or unformatted diskette, but does not establish a particular head, cable,
electronics, alignment, or media fault. Neither diskette is independently
qualified as known-good, and only cylinder zero has been tested.

The replacement has not been formatted, and no filesystem was identified because
its boot sector remains unreadable. The next useful distinction would come from
checking this diskette in another working drive or inspecting/cleaning the
suspect drive's head path; no further destructive operation is queued.
