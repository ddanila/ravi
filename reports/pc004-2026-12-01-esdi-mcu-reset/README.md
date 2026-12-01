# IBM 15F6587 reset on the emulated 80C31

The [86Box firmware branch](https://github.com/ddanila/86Box/commit/7d34b25ba7c1372961248d8a9c62c1e2eefe0b83) contains a standalone reset probe and a regression test for external memory accesses using P2 and R0/R1. The source base is the same ba20e1d5 used for the Model 80 reference-disk rehearsal.

## Reproduction

From that 86Box checkout, with a local copy of the archived revision 0004 image, run the following in Bash. The first invocation checks the synthetic paging program. The second runs the ROM from reset, with a 10,000-machine-cycle ceiling and a stop on the first external memory transaction.

```sh
rom=/absolute/path/to/15F6587.BIN
printf '%s  %s\n' ef9a537b6abd13d3dbc9cb9fe71e31c709a915a29563265b204329e6736ac6ec "$rom" | sha256sum -c - &&
cc -std=c11 -O2 tests/disk/esdi_mcu_reset.c src/disk/emu8051/{core,disasm,opcodes}.c -o /tmp/esdi-mcu-reset &&
/tmp/esdi-mcu-reset && /tmp/esdi-mcu-reset "$rom"
```

Observed first bus cycle: `PC=0b6d MOVX write [c006]=00`. The two host BIOS ROM halves and the archived 16 KiB adapter microcode serve different processors.

## First board behavior requiring investigation

A separate exploratory run substituted byte-addressable readback memory for external devices. In that experiment the ROM entered the diagnostic at 1066h. It programs the four bytes 4074h–4077h from the firmware table, strobes 4071h, and reads 4072h at PC 10F8h. The code at 10F9h compares the result with ABh (DPL). The memory-only experiment returned zero. On this path the ROM recorded diagnostic 06h, substep 01h. This is a result from a deliberately incomplete model, not an observed PC004 board failure or the later 16h drive configuration error.

Further work requires modeling how the control strobes and programmed state generate readback at 4072h/4073h. The expected constants in the self-test provide checks on that model. Returning the expected value solely based on the instruction address would invalidate the diagnostic.

The stock behavioral controller separately passed the existing reference-disk rehearsal with unchanged source-image SHA-256 d3cc2ad2459a35a237698909aed6de4d0106d873c3c4a4814ef9a87c3372f5f5. The processor probe has not yet been connected to the guest MCA controller, DMA or virtual media.
