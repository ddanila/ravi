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
