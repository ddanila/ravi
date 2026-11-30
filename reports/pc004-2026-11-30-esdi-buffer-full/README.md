# PC004: 16 KiB ESDI adapter-buffer test

This test exercises the volatile buffer exposed by the ESDI adapter, through
DMA channel 5. It does not issue disk-media read or write commands. **All nine patterns passed with zero mismatches**, comparing 147,456 bytes.
The original 16 KiB was restored and read back byte-for-byte, the final memory
map passed, and BASIC responded `OK`. No disk media was written. Live results
and completion state are recorded in [result.json](result.json).

## Range qualification

IBM's `ESDI.DGS` queries adapter information at 509Fh, reads returned byte 7 at
50B1h, subtracts ASCII `0`, and indexes the six-byte table at 4B86h:
`20 01 02 04 08 10`. PC004 returned words
`06E9 0000 3034 3030 0000 0000`; byte 7 is `30h`, selecting **32 blocks of
512 bytes (16 KiB)**. This is the range selected by IBM's diagnostic for this
response, not a claim about every RAM chip or hidden firmware workspace.

The routine at 54FEh fills block-count × 256 words, uses BIOS Write Buffer and
Read Buffer, and compares the result. The BIOS passes the count as the second
command word. Adapter firmware revision 0004 extracts that count and programs
the buffer DMA count as count × 256 words − 1, resetting the buffer pointer.
[extent-evidence.json](extent-evidence.json) records source hashes, offsets and
raw instruction bytes. These are archive binaries; their byte identity with the
installed ROM has not been established. The fresh live adapter response is
captured separately in `adapter-info.response.bin`.

Primary references: [IBM ESDI Technical Reference](https://www.ardent-tool.com/docs/pdf/ibm_esdi_trm.pdf),
[IBM Common Interfaces](https://www.ardent-tool.com/docs/pdf/84F9735_PS2_Hardware_Interface_Technical_Reference_Common_Interfaces_Oct90.pdf),
and IBM diagnostic/BIOS/microcode archive evidence recorded above.

## Procedure and recovery

The runner validates the memory map, saves the entire buffer to `original.bin`,
and makes a verified RAM backup at physical 24000h–27FFFh. DMA and pattern
scratch occupy 20000h–23FFFh. Each payload preserves CPU registers and returns
to the resident BASIC receiver; a separate upload then verifies `OK`.

Nine patterns cover the full range: constant words 0000, AA55, 55AA, FF00,
00FF, FFFF; a repeating byte cycle 1–255; word addresses 0000–1FFF; and their
bitwise inverses. The first seven come from IBM's diagnostic. This run performs
one pass per pattern, rather than IBM's repeated stress loop. Each write is
followed by a different host-RAM prefill, a complete read, and a byte comparison.

Finally, the RAM backup is copied back, written to the adapter and read back
for comparison with the local original. Every transfer checks ready/completion
interrupts and DMA terminal count. DMA address/count/mode and adapter POS are
restored; adapter DMA is off and channel 5 remains masked. The original DMA
mask bit cannot be read through this interface.

A synchronized test failure triggers the qualified DMA-off adapter reset and
restoration. If serial framing becomes uncertain, the runner stops uploading
instead of blindly executing another payload; it retains both backups. No
computer reset is part of this procedure.

## Reproduction and validation

```
python3 tools/ps2_basic/run_esdi_buffer_test.py \
  --port /dev/cu.usbserial-2110 --output reports/NEW-UNIQUE-DIRECTORY
```

Requires this PC004 configuration and the resident 1024-byte BASIC receiver.
Do not run concurrent serial clients. The map, adapter information and POS
checks intentionally reject an unexpected machine/configuration.

118 PS/2 automated tests passed, including full-size DMA completion and timeout
cleanup, scratch/backup boundaries, register preservation, copy corruption,
large binary serial frames, restoration after a simulated mismatch, and refusal
to upload blindly following serial uncertainty.

This pass establishes working buffer transfers for the full 16 KiB range and
these RAM patterns. It does not establish a working ESDI drive interface or
resolve the HDD's previously observed configuration/Command Complete failure.

The run completed 2026-11-30T15:29:22.759586+00:00. All 21 buffer transfers
reported ready EBh, completion E1h and terminal count FFFFh. Saved DMA
registers remained `AA AA 5C AA AA 40`. The original/restored SHA-256 is
`52a2a781d8258bf920cbc098cba2d4b9153998b2ff3c69ebe77d3fd5f6158770`.
