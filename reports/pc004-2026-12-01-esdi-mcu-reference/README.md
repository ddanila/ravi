# Reference Diskette with the firmware-backed Adapter/A

86Box fork commit `6f2aa72d9` ran IBM Reference Diskette 1.12 in a Model 80
Type 1 with fresh NVRAM and an empty disposable ESDI disk image. Automatic
configuration completed and the adapter BIOS installed successfully on reboot.
The earlier rehearsal reached POST error 10482. The corrected device exposes
live POS bytes to the MCU, implements the wrap lines, and keeps Busy asserted
through the final command-word read.

The diagnostic COM program verified one BIOS disk, IRQ14 handler
`DC00:09F4`, configured POS bytes `55 17`, microcode revision `0004`, and
the firmware's six-word geometry result. The final interpreter message is
expected because this test replaces COMMAND.COM with the diagnostic on a
copy of the floppy. The original reference image's hash was unchanged.

```sh
PYTHONPATH=src python3 tools/ps2_basic/rehearse_esdi_reference.py --firmware \
  --emulator build/esdi-86box/src/86Box --roms build/ps2-env/roms \
  --reference-image build/esdi-audit/rf7080a/rf7080a.img \
  --output build/esdi-reference-mcu-reproduction
```

A separate MCA smoke test verified the firmware's adapter wrap with no
drive attached, both live POS settings, buffer DMA, healthy geometry, and
the missing Command Complete failure. The firmware-backed media code
still uses a synthetic defect map. This run covers reference configuration
and BIOS installation. IBM low-level formatting and hard-disk boot remain
to be verified.

## MCU track format trace

On fork commit `f5362ff89`, Format Prepare (`0617 55AA`) succeeds and
Format Unit (`0616 0000`) passes both defect-map readers. At ROM address
`1653h`, the MCU starts a diagnostic track write in physical cylinder 579.
It sets register `407Ah` to `20h`, starts the sequencer with `4078h=16h`
and `4079h=17h`, and streams five-byte headers through `40E1h–40E5h`.
The 35 diagnostic records have consecutive addresses 0 through 34 and
area byte `10h`. The control byte is `40h` on the first record, zero on
the intervening records, and `80h` on the last record.

In an instrumented experiment, exposing status `40h` for each written
header, with one `10h` read between headers to let the previous operation
drain, advanced the MCU through all 35 records. Writing `1Fh` to `4078h`
takes the sequence to the final `10h` status. With provisional diagnostic
read data the MCU then cleared carry at `2DB0h` and entered the user-media
loop at `2DF6h`. The first user-media header at cylinder zero was all
`FFh`, followed by ASIC error `84h` and repeated retries. The experiment
only drove the handshake and used zero-filled diagnostic reads. The
persistent image still needs a track-write implementation and correct
user-media headers before this supports low-level formatting.
