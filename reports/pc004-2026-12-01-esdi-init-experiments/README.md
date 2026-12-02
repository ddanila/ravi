# PC004: initialization hypothesis and offline experiment kit

2026-12-01. Working assumption requested by the owner: the IBM 90X8528 Type
0667 and its cables work, and our software is missing an initialization step.
All work here is offline. No physical serial port was opened, no PC004 setup
was changed, and no physical HDD operation was executed.

## Findings that change the next experiments

1. **The IBM reference disk works in a Model 80 VM.** A fresh 86Box Model 80
   Type 1 boots the Model 70/80 Reference Diskette **Version 1.12**, performs
   automatic configuration, restarts, and returns a successful INT13 AX=1C0A
   device-configuration reply. The precise source image is
   [rf7080a.zip](https://www.ardent-tool.com/disks/rf7080a.zip), with extracted
   image SHA-256 `d3cc2ad2459a35a237698909aed6de4d0106d873c3c4a4814ef9a87c3372f5f5`.
   The rehearsal uses writable copies: configuration changes the working
   diskette. The supplied source image is checked unchanged.
2. **Continuous enabling is an untested physical difference.** Earlier reset
   and query calls restored disabled POS between operations. The combined
   profiles now hold the adapter enabled through reset completion, an optional
   settling interval, and configuration acquisition. Every exit restores 14/27.
3. **IBM's POST resets twice.** Executing the archived BIOS's actual entry code
   gives reset → Get POS → reset → adapter wrap → 17 buffer pattern transfers
   → drive-zero seek/verify → drive-one seek/verify. The raw experiment matrix
   includes two short resets and a hardware-then-soft-reset sequence, as well
   as one reset and the original longer reset hold.
4. **Reference setup provides a POS comparison.** The virtual Get POS reply is
   `05EA FFDD 5517 0080 0000`; this emulator packs POS2/POS3 in the word 5517
   as 55/17. Compared with physical 14/27, the relevant differences are card
   enable, POS2 bit 6 (fairness control), and the burst field in POS3. Prepared
   profiles isolate these bits. They retain primary ports, DMA channel 5,
   disabled ROM decoding during raw probes, and exact original-state restoration.
   Burst/fairness primarily concern arbitration/transfers; they are testable
   differences, not demonstrated explanations for a non-DMA query failure.
5. **INT13 can be wrapped by DOS.** After configuration the VM has one BIOS
   disk and INT76 at DC00:09F4. DOS hooks INT13 at 0070:220E. The DOS probe
   therefore identifies the adapter through its IRQ14 option-ROM handler,
   rather than incorrectly refusing a legitimate DOS INT13 wrapper.

The synthetic HDD geometry is deliberately a fixture, not a measurement of
PC004's drive. The VM's successful configuration block was
`0609 0008 2DF3 0002 0247 2307`. See [BIOS output](bios-query.txt),
[rehearsal record](reference-rehearsal.json), and [real-BIOS traces](bios-lab.json).

## Prepared raw initialization matrix

All sixteen profiles compile for both the original 1024-byte BASIC receiver
and the monitor backend: 32 payloads, plus the standalone DOS probe.

| Profile | Difference being tested |
| --- | --- |
| baseline | Original two-device configuration queries |
| device0 | Exclude the second device from the experiment |
| bios-handshake | Check Busy and CIR-full before every command word |
| settled-query | Delay before querying while continuously enabled |
| bios-reset | IBM-style short reset pulse, completion capture only |
| bios-reset-query | Short reset and query in one enabled interval |
| bios-reset-strict-query | Above, plus IBM-style command-state checks |
| bios-reset-settled-query | Above, plus delay after reset completion |
| double-bios-reset-query | Two short reset/completion cycles, then strict query |
| hardware-soft-query | Completed short hardware reset, completed soft reset, query |
| burst8-query | POS3 temporary 1F instead of 2F |
| fairness-query | POS2 temporary 55 instead of 15 |
| reference-pos-query | Both reference-style arbitration/burst choices |
| reference-pos-reset-query | Reference-style POS plus short reset and strict query |
| long-reset-query | Existing long reset hold, followed by query without disabling |
| soft-reset-query | Soft reset and query without disabling between them |

The short pulse uses the BIOS's sixteen LOOP iterations; it is not asserted
cycle-identical to an interrupt-enabled BIOS execution. The settle delay is
1,000,000 bounded IN/LOOP iterations, not a calibrated duration. For two-reset
profiles the reset record contains the final reset; the first must have been
consumed successfully before the second is issued. Neither reset sequence
bypasses self-test before reset completion.

Strict-handshake stage **8** means Busy was lost/not asserted or the first CIR
wait expired. It is a protocol failure, not drive error 16h. Existing stage
codes and default wire format remain unchanged. The ordinary completion,
query, hard-reset and soft-reset binaries were compared with the pre-change
sources and remain byte-identical without experimental definitions.

## Using the kit later

Build without connecting to any machine:

```sh
python3 tools/ps2_basic/prepare_esdi_init.py --output build/my-esdi-kit \
  --reference-image build/esdi-audit/rf7080a/rf7080a.img
```

This produces payloads, `ESDIBIOS.COM`, a pristine `REFDISK.IMG` copy and a
SHA-256 manifest. The committed [manifest](manifest.json) identifies this run.
The reference disk is a raw 1.44 MB floppy image, not a collection of files to
copy onto an arbitrary nonbootable diskette.

For the previously qualified **disabled 14/27 configuration**, a single profile:

```sh
python3 tools/ps2_basic/run_esdi_info.py --port PORT --backend basic \
  --output reports/new-esdi-single --init-profile bios-reset-settled-query
```

Or the bounded campaign, in the matrix's recorded order:

```sh
python3 tools/ps2_basic/run_esdi_init_campaign.py --port PORT --backend basic \
  --output reports/new-esdi-campaign
```

Use `--backend monitor` only after that backend is qualified on the machine.
The exact existing inventory/map guards still apply: these raw profiles are
not for an arbitrary machine or a newly configured/enabled card. A failed
transport, handshake, timeout, POS restoration or return probe stops the
campaign before another profile. Captured controller failures such as 16h are
retained and allow the next bounded experiment. `capture_success` and
`device_configuration_success` are distinct fields; campaign completion does
not imply a recovered disk. No unbounded retries are performed.

For the **normal configured BIOS path**, boot the IBM reference disk, save
configuration, restart, and run `ESDIBIOS.COM` under DOS. The program performs
only AH=08, AX=1C0C (POS), AX=1C0B (adapter configuration), AX=1C0A (drive-zero
configuration). It refuses if the expected IBM adapter option ROM cannot be
identified through INT76. It does not initialize an option ROM by calling its
entry point manually. Output rows contain requested AX, then returned AX, BX,
CX, DX, FLAGS, and sixteen words of zero-initialized response space. FLAGS bit
0 is carry; AH is the BIOS error. BIOS calls use IBM's own timeout policy.

The emulator's special query disk replaces its copy's COMMAND.COM with this
program solely to run it automatically at boot. Its final **“Bad or missing
Command Interpreter”** message is expected when that diagnostic exits; the
original reference image is untouched. On a normal DOS disk use the utility
as an ordinary COM program instead.

## Reproducing the software experiments

With Unicorn installed, the archived ROM halves from the earlier audit, and
NASM available:

```sh
python3 tools/ps2_basic/esdi_bios_lab.py --bios-directory build/esdi-audit \
  --output /tmp/esdi-bios-lab.json
PYTHONPATH=src python3 -m unittest discover -s tests -p 'test_ps2_esdi*.py' -v
```

`esdi_bios_lab.py` validates ROM hashes and executes actual x86 BIOS code in
Unicorn. Six POST scenarios cover one/two drives, failed drive operations,
reset failure, accepted wrap 1Eh and rejected wrap failure. Six sender scenarios
cover ready/delayed CIR, stuck CIR, initial Busy, absent Busy and lost Busy.
Additional tests exercise two- and four-word commands. Synthetic INT13 services
substitute for the controller during POST, and synthetic ports during sender
execution. Unknown services/ports fail closed; instruction budgets bound runs.
This tests control flow, not an actual 8031 firmware/drive handshake.

To reproduce the complete reference-disk flow with the existing automation build:

```sh
PYTHONPATH=src python3 tools/ps2_basic/rehearse_esdi_reference.py \
  --emulator build/ps2-env/86build/src/86Box --roms build/ps2-env/roms \
  --reference-image build/esdi-audit/rf7080a/rf7080a.img \
  --output build/new-esdi-reference-run
```

The tested 86Box source pin is `ba20e1d55b25e524341dd79b3b44c03c6ab33c19`,
with AUTOMATION enabled. Put adapter BIOS halves at
`roms/hdd/esdi/90x8969.bin` and `90x8970.bin`, in addition to the Model 80 Type 1
system ROMs. Source and binary identities are recorded in the results.

## What the experiments can and cannot settle

The reference-disk flow and host command sequencing can be reproduced now.
However, [86Box's ESDI model](https://github.com/86Box/86Box/blob/ba20e1d55b25e524341dd79b3b44c03c6ab33c19/src/disk/hdc_esdi_mca.c)
constructs configuration directly from virtual geometry; it does not execute
the adapter's 8031 microcode or model the IBM 0667 serial handshake. Its passing
result does not rule out a missing physical initialization step. The earlier
0004/0007 firmware byte comparison still applies; no ROM flashing is prepared
as a demonstrated cure.

The suite covers the concrete remaining host-software differences found in
IBM's code and reference setup. It cannot exhaust every hypothetical timing,
firmware revision or undocumented command. Reserved commands, fabricated
geometry/validity state, park-head commands and destructive format variations
are not needed to test this initialization hypothesis. A real firmware/drive
co-emulator would need the adapter ASIC/GPIO behavior and the 0667 drive-side
implementation; a model that simply assumes successful configuration cannot
answer that question.

The strongest next comparison is now ready: stock reference configuration and
BIOS queries versus our continuously-enabled reset/query profiles. If only a
particular profile succeeds, its isolated change identifies the missing step;
if only stock BIOS succeeds, retain its POS and IRQ/vector state for the next
comparison. This investigation does not assume a defective cable or drive.

## Validation

- 62 ESDI-focused tests pass, including all sixteen profiles, repeated-reset
  bounds, Busy/CIR failures, cleanup validation, campaign stopping, DOS refusal
  and DOS-wrapper handling, and actual archived BIOS control flow.
- Full suite: 300 tests run, 48 unrelated external-fixture tests skipped;
  all executed tests pass. The memory-monitor example also passes.
- The complete reference-disk rehearsal passes from fresh virtual NVRAM,
  including direct POS capture and a successful BIOS query. The original image
  hash is unchanged. The final virtual adapter POS is `ff dd 55 17 00 80 00 00`.
- Changed Python files pass Ruff lint/format checks. Repository-wide checks
  still flag pre-existing lint in `reports/pc004-2026-12-01-floppy-disk4-dma-retry/run.py`
  and formatting in that file plus four floppy-related files; these unrelated
  files were not changed. The previous ESDI audit extraction script was formatted.
- The existing firmware-inspection hash/byte assertions pass again. No physical
  qualification is claimed for any new experiment or the DOS utility.

## Planned direct option-ROM initialization from the loader

Can IBM's adapter BIOS discover drive 0 when invoked from the running loader,
with temporary MCA settings and without a Reference Diskette or power cycle?
This experiment is pending in both 86Box and PC004. The existing BIOS query
utility assumes startup has already run.

1. Rehearse on the firmware-backed Model 80 with the adapter initially disabled
   and its BIOS uninstalled. Record slot ID, POS, BIOS disk count and INT 13h
   and INT 76h vectors. Save the loader state needed to regain control.
2. Select conflict-free temporary POS settings, enable the adapter and map
   its ROM. Record its address, declared length, checksum and hash. Inspect
   the actual entry code and establish the POST caller's register, stack,
   interrupt and return conventions before constructing the loader call.
3. Invoke startup once. Record whether it returns, the resulting vectors and
   BIOS disk count. If the ESDI handler installed, issue read-only AH=08h and
   AX=1C0Ah queries. Record carry, AH and the returned configuration. Collect
   these observations before resetting the adapter or restoring POS.
4. Compare a healthy emulated drive with the missing Command Complete fault.
   Verify the loader can recover, including restoring any vectors that point
   into the option ROM before unmapping it. Then repeat on PC004 after
   checking its ROM revision and mapping. Leave saved setup and disk contents
   intact.

Drive detection and a successful configuration query on PC004 would show that
the live IBM startup path is sufficient. A matching 16h after verified startup
would narrow the investigation to drive-configuration acquisition. A failed
ROM call or missing BIOS handler is a separate outcome and cannot establish
what the drive returned.
