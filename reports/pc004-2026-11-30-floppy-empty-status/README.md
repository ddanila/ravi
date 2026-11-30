# PC004 floppy: initial empty-drive snapshot

The owner reports no diskette inserted. A read-only payload collected sixteen
samples of ports 03F0, 03F1, 03F2, 03F4 and 03F7. No floppy command, motor-control,
DMA, CMOS, POS or media write was issued. The map guard passed and a separate
fresh upload returned `OK\r\n` afterward.

| Register | Observed |
| --- | --- |
| Status A, 03F0 | 56h |
| Status B, 03F1 | C0h or D0h |
| Drive control read, 03F2 | FFh |
| Main status, 03F4 | 80h in every sample |
| Rate/change, 03F7 | FEh |

MSR 80h indicates ready for a host command, direction host-to-controller, and
no busy/seek bits. This establishes plausible controller register access, not
successful command execution or functioning media mechanics. SRB motor-enable
bits 0 and 1 are clear. Changing SRB bit 4 alone does not establish a media write.
03F2 returning FFh must not be treated as a restorable motor/control value: the
later common reference describes a readable register, but this observation does
not qualify that facility on the installed controller revision. No writes were
made to test it. Rate/change bit 7 is set; it is a change indication, not proof
of whether media is inserted or formatted. Preserve raw values for comparison.

The BDA equipment word is 4223h (diskette present, one configured drive). The
configuration battery issue means BIOS state is evidence to record, not enough
to assume BIOS disk services are safe to call without bounded recovery.

Next: insert a diskette, preferably write-protected. Unknown formatting is fine
for identification/read attempts; no format or write is authorized by this test.
A controller command/read implementation still needs qualification, including
motor cleanup and bounded timeout, before execution. No sector has been read.

The payload's two Unicorn tests check exact output, allowed port reads, UART-only
port writes, stack-only memory writes, unchanged code, CPU state/far-return
preservation and UART timeout. Live data and the payload hash are in result.json;
status.bin and map.bin retain the original snapshots.

Sources: IBM [Hardware Interface Technical Reference, common interfaces](https://www.ardent-tool.com/docs/pdf/84F9735_PS2_Hardware_Interface_Technical_Reference_Common_Interfaces_Oct90.pdf),
Diskette Drive Controller chapter, register descriptions (the available compiled
PDF contains September 1991 replacement pages); IBM
[Model 80 Technical Reference](https://www.ardent-tool.com/docs/pdf/PS2_Model_80_Technical_Reference_May88.pdf),
system-board POS register 2.
