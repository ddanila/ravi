# PC004 ROM BASIC serial bootstrap

Experimental receiver for the IBM PS/2 Model 80 (8580-071). On 2026-11-30,
BIOS reported COM1 at 03F8h and BASIC received decimal 65 from the Mac at
9600 8N1. The receiver then completed two consecutive uploads of probe.asm
through /dev/cu.usbserial-2110. Each upload echoed and verified all 1024 RAM
bytes, received a single G command, and returned exactly `OK\r\n` to the host.
No user intervention occurred between uploads. This qualifies the probe's
execution, return to BASIC, and subsequent reload on PC004. Interrupted-transfer
recovery and arbitrary payloads have not been hardware qualified.

The receiver uses a 1024-byte integer array in BASIC's default data segment.
All scalar variables are created before the array to avoid relocating it when
variables are added. Do not introduce new variables while a transfer is active.
The code is position independent and entered by a BASIC far CALL without
arguments. Payloads must preserve BASIC's registers, stack, segments and flags,
and return with RETF. They cannot assume a DOS environment.

From the existing three-line receive test, press Ctrl+Break. Keep lines 10 and
20; enter lines 5, 15, 30, 40, 50 and 60 from receiver.bas, then RUN.

Build and upload the returning probe:

```sh
nasm -f bin tools/ps2_basic/probe.asm -o build/ps2-basic-probe.bin
python3 tools/ps2_basic/send.py --port /dev/cu.usbserial-2110 \
  --execute build/ps2-basic-probe.bin
```

The host pads the payload to 1024 bytes and waits for each byte to be echoed
from the destination RAM before sending the next. Only after all echoes match
does it send G to execute. Without --execute it sends R to discard the block
and restart reception. There are no automatic retransmissions or execution
retries. This checks byte delivery, not payload safety or immunity to later RAM
corruption. A bad echo or timeout requires Ctrl+Break and RUN to resynchronize.

The probe emits OK followed by CR/LF and returns. Its UART transmit waits are
bounded, so a nonresponsive UART also returns to BASIC. After return, the BASIC
program automatically waits for another full block. Sending the probe twice
checks this return/reload path on hardware.

Ctrl+Break and RUN recover interrupted transfers without retyping. This is
RAM-only: power loss, reset, corrupted BASIC memory, or arbitrary hanging
payloads are not recoverable by this mechanism. No watchdog is installed. Keep
experiments bounded and returning until a persistent boot medium exists.

The sender's tests use a pseudo-terminal to check verified execution, discard,
corrupted echoes, and receive timeouts. The probe is also checked in a 16-bit
CPU emulator for both successful transmission and UART timeout, including the
far return and register/flag preservation. These do not qualify ROM BASIC or
the physical machine.

## Bounded scratch RAM test

`ram512.asm` tests only bytes 512..1023 of the receiver's existing array. The
assembler enforces that code and constant data fit in bytes 0..511. It performs
12 byte-pattern write/read passes (00, FF, AA, 55 and eight walking-one values),
then two word-index passes (index and inverse index), and clears the scratch
area back to the uploaded zeros. Both success and mismatch paths return to
BASIC; serial transmit polling is bounded. It does not disable interrupts or
access other RAM except its ordinary stack frame. It is not a whole-memory,
retention, or comprehensive coupling-fault test, and cannot guarantee recovery
from physical faults affecting the running code or BASIC itself.

```sh
nasm -f bin tools/ps2_basic/ram512.asm -o build/ps2-basic-ram512.bin
python3 tools/ps2_basic/send.py --port /dev/cu.usbserial-2110 \
  --execute build/ps2-basic-ram512.bin
```

On 2026-11-30 PC004 verified the 1024-byte upload and returned exactly
`RAM512 PASS 14\r\n`. A subsequent upload of the original probe verified all
1024 bytes and returned `OK\r\n`, without user intervention. This establishes
the tested scratch region passed and the return/reload path remained working;
it says nothing about the rest of the installed memory.

`tests/test_ps2_ram512.py` uses NASM and optional Unicorn to exercise success,
injected scratch-memory mismatch, and UART timeout. It checks write boundaries,
complete pass coverage, register/flag preservation, scratch cleanup and far
return at a nonzero entry offset. Run alongside sender tests with:

```sh
python3 -m unittest discover -s tests -p 'test_ps2*.py'
```

## Qualified conventional-memory window

`map.asm` reads six entry-state words (CS, DS, ES, SS, SP, payload offset), the
256-byte BIOS data area, and the 1024-byte interrupt vector table. It sends
`MAP1`, the six little-endian words, BDA, then IVT. It writes only its stack
frame and the UART, and has bounded transmit polling. CPU emulation checked its
exact 1296-byte output and register-preserving far return, including UART timeout.

PC004 reported CS=DS=ES=SS=0060h, SP=FFF4h, payload offset 0949h, 639 KiB of
conventional RAM, and EBDA segment 9FC0h. No interrupt vector pointed into
conventional RAM above physical address 00500h. ROM BASIC's 64-KiB workspace
starting at physical 00600h therefore ends below 10600h. We conservatively
preserve everything below 20000h and everything at or above 9C000h. This leaves
a test window of 20000h..9BFFFh (496 KiB), excluding the entire BASIC workspace,
receiver, stack, IVT/BDA, a lower guard region, a 15-KiB upper conventional
guard region, EBDA, video memory, and option/system ROM space.

The BDA word at 40:13h excludes EBDA; 40:0Eh gives its segment on PS/2 systems.
See IBM's [BIOS Interface Technical Reference, April 1987](https://bitsavers.trailing-edge.com/pdf/ibm/pc/ps2/PS2_and_PC_BIOS_Interface_Technical_Reference_Apr87.pdf).
The configuration errors mean these observations are not proof of total fitted
RAM or the configuration of extended memory. Extended memory is not touched.

`region.asm` is deliberately specific to this observed PC004 layout. Assembly
rejects ranges outside the window, calls larger than 32 KiB, and partial
512-byte blocks. Runtime guards require the four entry segments and the BDA
limits above. Each 512-byte block is backed up in the upper half of the existing
BASIC array, tested using the same 14 pattern passes, restored, and compared
against its backup. A mismatch stops further testing after restoration. A
restoration mismatch reports `RESTORE FAIL`; a changed layout reports
`REGION REFUSED` before any target-memory write. Every response path returns to
BASIC, including bounded UART timeout. Physical faults affecting the executing
code or BASIC can still prevent return.

`run_regions.py` first collects a fresh map and checks the segments, BIOS limits,
and interrupt vectors. It then uploads and executes 15 sections of 32 KiB and
one section of 16 KiB, checking each response and stopping on any unexpected
result. A final original `OK` probe checks the return/reload path. Results are
saved incrementally with each payload's SHA-256; there are no automatic retries.
Use a new output directory for each run:

```sh
python3 tools/ps2_basic/run_regions.py --port /dev/cu.usbserial-2110 \
  --output reports/pc004-2026-11-30-conventional
```

Tests cover map rejection, full 32-KiB restoration and write boundaries,
injected memory mismatch, changed BIOS limits, UART timeout, and preservation
of registers/flags and the far return. The test checks each 512-byte block
separately: it does not establish absence of aliases between blocks, long-term
retention, all coupling faults, or correctness of untested/extended memory.

Hardware run on 2026-11-30: all 16 sections returned `REGION PASS\r\n`, covering
507904 bytes (496 KiB). The final probe returned `OK\r\n` without intervention.
The [saved result](../../reports/pc004-2026-11-30-conventional/result.json)
contains range boundaries, payload hashes, responses, and timestamps; the
adjacent `map.bin` preserves the read-only snapshot used for qualification.
