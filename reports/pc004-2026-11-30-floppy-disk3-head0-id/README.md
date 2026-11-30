# PC004 third diskette: side-0 failure with index pulses present

The owner inserted a third diskette and authorized another read-only comparison.
Its independent known-good status was not confirmed. No format or media write
was issued. Both Read ID operations used the audited variant: Sense Drive Status,
254 ms head-load setting, conservative command/result spacing and Status A
sampling during execution.

| Operation, cylinder 0 at 500 kbps | Result |
| --- | --- |
| Head 0 Read ID | `40 01 00 00 01 0A 02`: missing ID address mark; no valid ID |
| Head 1 Read ID | `04 00 00 00 01 07 02`: valid C0/H1/R7/N2 |
| Head 1 sector 7 read | 512 zero bytes; `44 80 00 00 01 07 02`, qualified end-of-track termination without CRC/overrun errors |

Unlike the second diskette, this diskette produced index pulses during the
head-0 audit: 112 transitions in the pre-command window and 6 in the execution
sampling window. Head 1 produced 98 and 2, respectively. Consequently the head-0
failure on this diskette is not just the previous bounded timeout with no sampled
index transitions: the controller completed with a missing-address-mark error.

Live head selection matched the command on both sides. Head 0's command SRA was
46h, execution OR/AND C6h/42h (head bit clear); head 1's command SRA was 4Eh,
execution OR/AND CEh/4Ah (head bit set). ST3 was 30h/34h, including track zero.
The CHRN-looking bytes in the failed head-0 result must not be treated as a valid
ID; failure status takes precedence and fields may retain earlier information.

All three operations ended with MSR 80h, motors off and a fresh BASIC `OK` probe.
The recovered sector SHA-256 is
`076a27c79e5ace2a3d47f9dd2e83e4ff6ea8872b3c2218f66c92b89b55f36560`.
Full artifacts are here and in sibling directories
`pc004-2026-11-30-floppy-disk3-head1-id` and
`pc004-2026-11-30-floppy-disk3-head1-sector7`.

Three diskettes have now shown failure on side 0 and readable sectors on side 1.
This strengthens suspicion of the drive's side-0 path over a single bad diskette,
without establishing a particular head, contact, electronics or alignment fault.
All observations remain limited to cylinder zero; none of the diskettes was
independently demonstrated good in another drive. No new code or test changes
were needed; the previously qualified/audited payloads were reused.
