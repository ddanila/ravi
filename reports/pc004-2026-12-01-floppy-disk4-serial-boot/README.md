# Fourth diskette: initial PIO attempt failed verification

The original boot sector was readable and backed up before the single PIO write.
The write transferred 512 bytes and returned ST0=40/ST1=80 (abnormal EOT), not
normal completion. Three readbacks returned missing address mark, data CRC
error, and missing address mark respectively. No loader installation was
established by this attempt. All calls returned to BASIC with the motor off.

The subsequent installed-BIOS audit and owner-authorized DMA retries are in
`../pc004-2026-12-01-floppy-bios-audit` and
`../pc004-2026-12-01-floppy-disk4-dma-retry`. Those later results supersede the
failed installation status here. The original boot sector remains backed up.
