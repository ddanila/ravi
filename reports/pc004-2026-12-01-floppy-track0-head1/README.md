# PC004 floppy recheck after cable movement and dust removal

Fresh ROM BASIC receiver verified twice before these read-only tests. Owner
reported moving cables/removing some dust; this is not proof of the cause.

At 500 kbps, three audited Read ID attempts per head all succeeded on cylinder
zero. See sibling `pc004-2026-12-01-floppy-head{0,1}*` captures. This differs
from the prior session's head-zero Read ID failures.

Data reads on the inserted diskette:

| Capture suffix | Operation | Result |
| --- | --- | --- |
| floppy-boot | C0 H0 R1 | No data, ST1=04, zero bytes |
| floppy-data-head0 | C0 H0 R5 | No data, zero bytes |
| floppy-data-head1 | C0 H1 R5 | 512 bytes, successful EOT termination |
| floppy-boot-settle | C0 H0 R1, recalibration, 254 ms head load | No data, zero bytes; restored track zero |
| floppy-track0-head1 | C0 H1 R1..18, recalibration, 254 ms head load | All 9,216 bytes, successful EOT termination; restored track zero |
| floppy-head0-r16-18 | C0 H0 R16..18, 254 ms head load | 1,024 bytes then ST1=01/ST2=01 (missing data address mark); incomplete |

Every operation ended idle with motors off and a separately uploaded OK probe.
No diskette writes occurred. The partial head-zero transfer is saved as a
candidate, not marked as a successful three-sector read. No full disk image was
created: the owner chose to try another diskette before imaging proceeded.
Head-zero reads are now partially possible, but media, drive, and connection
faults remain distinguishable only with further evidence.

The reader now permits 1..18 contiguous sectors within one track, bounded to
9,216 scratch bytes at 20000h..223FFh. The original one-sector defaults remain.
A full head-one track was hardware-qualified here. New emulator cases verify
full-track bounds/state preservation, overrun reset/return, and long head-load
configuration; all 26 floppy-ID tests pass. Spin count 300,000 is a PC004-specific
shorter delay, not a calibrated portable timer. Seek completion remains checked;
all positioned live calls confirmed restoration to track zero.
