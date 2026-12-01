# Fourth diskette: serial loader installed and repeatedly read back

After the user authorized repeated boot-sector writes, two DMA writes of the
saved 512-byte loader were performed on C0/H0/R1. Both returned normal status
`00 00 00 00 00 02 02`, reached DMA terminal count, restored channel-2 registers,
returned the head to cylinder zero, stopped the motor, and passed a fresh BASIC
`OK` probe. No format or computer reboot occurred.

The first write's three readbacks had data CRC errors. The second write's first
two readbacks also had CRC errors. Its third readback was CRC-clean and exactly
equal to the intended loader. Three additional, separate read operations then
all returned clean and exact data: sibling `...-dma-verify1`, `...-dma-verify2`,
and `...-dma-verify3`. Thus the last **four consecutive reads** verified all 512
bytes, including the reference-disk marker and boot signature.

Verified SHA-256:
`53446a468a0a30ddf2d0668e92c2eac9dc017914bfc908ba31a39cff44e1ec17`.

The original is retained in `../pc004-2026-12-01-floppy-disk4-serial-boot/`.
The diskette is ready for a separate boot trial; hardware boot has not yet been
tested. Earlier errors mean media/drive intermittency remains possible. Changing
PIO to DMA, adding command/result delays, and retrying writes happened together;
the evidence does not isolate a single root cause.

The owner subsequently authorized arbitrary write/format experiments on this
blank diskette. A DMA format option was prepared and tested, but not executed
because exact loader readback succeeded. The BASIC receiver remains available.

`run.py` records the one-session retry protocol and refuses to rerun if its
result.json exists. It is not a general-purpose disk installer and assumes the
same diskette has remained inserted. The normal installer now also uses DMA/TC
but retains its original-sector guard and one-write policy.
