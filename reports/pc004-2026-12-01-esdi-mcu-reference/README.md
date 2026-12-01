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
