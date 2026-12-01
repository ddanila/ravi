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

## Implementation status and handoff, 2026-12-01

The last verified firmware milestone on `ddanila/86Box:esdi/firmware-0004` is the standalone reset test above. The stock Model 80 rehearsal is the compatibility baseline. Its successful geometry reply came from the existing behavioral controller. [Baseline and reference-disk results](../pc004-2026-12-01-esdi-init-experiments/README.md)

**Resume at self-test 1066h.** Turn the exploratory run into a repeatable trace starting at reset. Capture the writes to 4074h–4077h, control transitions at 4071h, and the low/high readback at 4072h/4073h. Compare both table configurations and the sequence of expected words in the ROM. The first acceptance check is that state and strobes produce the expected sequence, including the first low byte ABh, and that the firmware advances past diagnostic 06h. The committed reset probe stops at C006h and does not reproduce this later trace.

| Remaining milestone | Evidence required to mark it complete |
| --- | --- |
| Adapter POST in 86Box | Register a selectable firmware-backed Adapter/A, load the verified microcode and host BIOS halves, and clock the MCU from virtual time. Map the board registers, RAM, MCA POS, command/status ports, IRQ and DMA. Run the stock BIOS reset and wrap checks and verify the full 16 KiB adapter buffer round-trip. |
| Healthy 0667 discovery | Implement drive selection, spindle and seek state, Ready, Command Complete and the ESDI serial configuration exchange. Run Reference Diskette 1.12 in a Model 80 Type 1 and trace a geometry reply through the firmware after restart. |
| PC004 fault comparison | With Ready and Selected asserted, withhold Command Complete. Record the firmware path, cached validity flag and guest status, compare with the physical capture of 1A16h, then restore healthy signaling and repeat from reset. [Physical status capture](../pc004-2026-11-30-storage-followup/README.md) |
| Sector transfers and factory format | Implement sector timing, data transfer, and persistent format metadata. Create disposable factory-prepared images with zero and one known defect. Run the original IBM formatter and inspect sector IDs, defect maps and spare allocation. [Formatter prerequisites](../pc004-2026-12-01-esdi-setup-audit/README.md) |
| Cold boot and recovery | Partition the formatted image, install DOS, cold-boot from HDD with the floppy removed, and verify persisted data at the first, last and remapped sectors. Test interrupted format, missing firmware and absent drive 1. Repeat the stock-controller baseline and archive the firmware-backed runs with source pins and image hashes. |

## ASIC diagnostic readback contract

The fork's reset test now accepts the ROM path followed by `--trace-asic`.
It runs the RAM-only negative control through the POST failure handler. At
`0C5Ch`, the substep is `B=01h` and carry is set. At `0D05h`, POST has
selected diagnostic `A=06h` and cleared `B`. These register values identify
two separate observations in the same execution.

Revision 0004's routine at `1066h` defines two test vectors. The following
values are firmware expectations extracted from the ROM.

| ROM table bytes loaded at 4074h–4077h | Consecutive 4072h/4073h words | Later bytes from 4073h |
| --- | --- | --- |
| 55 55 55 55 | AAAB, FFFF, 5555, AAAB | AA AA AA A2 |
| AA AA AA AA | 5555, AAAB, 0001, 0001 | 00 00 00 02 |

Each word read uses writes `C0h, C2h` to `4071h`, then reads the low
byte from `4072h` and high byte from `4073h`. The later read sequence
(`1FA5h`) reads `4073h` once immediately, then writes `C4h` and reads
three further bytes, with eight writes of `C6h` before each byte. The
repeat count makes repeated writes of the same control value significant.
The initial programming sequence also writes `C4h, C7h`, followed by
31 writes of `C6h`. These vectors constrain candidate clocking and
readback behavior. The firmware alone has yet to establish the internal
register recurrence that generates them.

The ASIC block is also used for sector ECC. IBM's [adapter technical
reference](https://www.ardent-tool.com/docs/pdf/ibm_esdi_trm.pdf) identifies
diagnostic 06h as an ECC register failure. In the firmware, setup at
`0D36h` loads `C2 20 82 20` into `4074h–4077h`. The correction path at
`1E77h` writes 32 syndrome bits to `4071h`, sending each byte least
significant bit first and using `C6h` or `C7h` for the bit value. It then
loads `82 20 82 21` into `4074h–4077h` and repeatedly writes `C2h`
until the low byte at `4072h` is zero or its search limit expires. It uses
the search count and the bit-reversed byte from `4073h` to locate and
correct the error in the sector buffer, then restores the normal parameters.

This establishes that consecutive identical `C2h` writes must advance
the ECC search even without intervening `C0h` writes. A model based solely
on register value transitions would miss those clocks. The parameter tables
and correction path provide independent constraints beyond the two POST
vectors. The archive inspector now verifies the corresponding ROM bytes.
