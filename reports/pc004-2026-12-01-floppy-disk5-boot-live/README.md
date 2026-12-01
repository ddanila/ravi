# Second loader diskette: hardware boot confirmed

The owner reports that the machine booted the second loader diskette and showed
`RAVI COM1 9600 ready` automatically, without pressing F1 or another key.

Two consecutive 1024-byte probe uploads were echoed and verified over COM1 at
9600 baud, executed, and each returned `OK\r\n`. The second upload establishes
that the first payload returned to the disk-loaded receiver successfully.
No BASIC program was typed or used for this boot session. No disk writes were
performed by these probes. The receiver remains ready for another payload.

This supersedes the earlier "hardware boot untested" status for diskette #5.
The first loader diskette (#4) has not yet been boot-tested.
