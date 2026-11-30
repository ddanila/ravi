# Offline ESDI firmware inspection

Published images downloaded from https://www.ardent-tool.com/storage/ESDI.html.
No ROM was installed, patched, or executed on PC004. These are archive images,
not a dump proving the installed ROM is byte-identical; live revision is 0004.

| Image | Bytes | SHA-256 | Byte sum modulo 256 |
|---|---:|---|---:|
| [15F6587](https://www.ardent-tool.com/storage/15F6587.zip) | 16384 | ef9a537b6abd13d3dbc9cb9fe71e31c709a915a29563265b204329e6736ac6ec | 0 |
| [04G3759](https://www.ardent-tool.com/storage/04G3759.zip) | 16384 | b0696fa0fee175caa029896a2df8f9791957afa83ed565dd77ea736f86e22319 | 0 |

ASCII revisions 0004 and 0007 respectively are at image offset 004Dh.
The following is a small manual 8051 disassembly of the 0004 image, not a full
firmware audit. External RAM addressing also depends on controller bank state.

```text
2100  78 3D       MOV R0,#3Dh
2102  E2          MOVX A,@R0
2103  20 E4 03    JB ACC.4,2109h
2106  02 21 A9    LJMP 21A9h
...
21A9  74 16       MOV A,#16h
21AB  80 38       SJMP 21E5h
...
21F8  78 0C       MOV R0,#0Ch
21FA  F2          MOVX @R0,A
```

This path generates 16h based on a cached bit, without performing a fresh disk
read at that branch. It supports the hypothesis that multiple failed commands
can repeat one initialization failure; it does not locate its physical cause.

At 01A2h the code calls 0F25h, complements carry, then stores it into bit 4 of
external RAM location addressed by R0=3Dh (01A6h..01ABh). Routine 0F25h loads
DPTR with 3100h, 3300h, 3600h, 3000h, 3700h, 3800h and 3500h in turn, calling
0F98h. That helper calls 074Ah and propagates failure by unwinding its caller.
The meaning of those controller transactions still requires tracing 074Ah and
checking the ESDI interface specification. Do not assume this proves damaged
on-disk metadata, and do not bypass the validity flag or invent geometry.

## Completed configuration-path and diagnostic investigation

The evidence now points to an interface/drive-initialization problem before a
normal sector read. It does **not** establish a bad platter, lost partition
table, or missing CMOS drive geometry. The strongest specific observation is
that the adapter sees drive 0 as Ready and Selected, but never sees Seek/Command
Complete asserted in our status captures. That signal is a prerequisite for
this firmware's configuration exchange.

This investigation covers the relevant initialization/error path, its serial
transaction helpers, status reporting, the host command dispatch table, the
IBM diagnostic entry points, and relevant differences between revisions 0004
and 0007. It is not a full correctness proof of every firmware routine or a
byte-for-byte verification of the installed controller ROM.

### Sources and reproducibility

Primary artifacts inspected offline:

- IBM controller microcode [0004](https://www.ardent-tool.com/storage/15F6587.zip)
  and [0007](https://www.ardent-tool.com/storage/04G3759.zip).
- IBM BIOS extension [90X8969](https://www.ardent-tool.com/storage/90X8969.zip)
  and [90X8970](https://www.ardent-tool.com/storage/90X8970.zip). Correct byte
  interleave is 90X8970 at even addresses and 90X8969 at odd addresses; the
  resulting signature is 55 AA 10. These BIOS images were not executed live.
- IBM `ESDI.DGS` from the [rf7080a reference disk archive](https://www.ardent-tool.com/disks/rf7080a.zip).
  The inspected module is 22,606 bytes, SHA-256
  `b4d068c9da5f620b1d72ba414cc49dd07264faa3834dd9621609b11146032fac`.
  Actual image directory timestamps differ from the archive index's advertised
  date; the hash identifies the exact artifact used here.
- [IBM ESDI adapter technical reference](https://www.ardent-tool.com/docs/pdf/ibm_esdi_trm.pdf),
  printed pages 45 and 50–51 for status bits and connectors.
- [ESDI interface specification scan](https://ftpmirror.your.org/pub/misc/bitsavers/pdf/micropolis/ESDI_spec_X3.170-90.pdf),
  PDF pages 43–44 and 58–63, sections 6.3 and 7.7. Despite the archive filename,
  identify the scanned document by its internal section/page content rather
  than assuming its publication edition from the filename.

`ndisasm` was used for the x86 binaries. The [udis 8051 opcode table](https://github.com/jefftranter/udis/blob/master/8051.py)
was used with a local address-formatting wrapper for selected 8051 ranges;
critical instruction bytes and targets were checked manually. No downloaded
code was executed on PC004.

[static-audit.json](static-audit.json) records hashes, checked byte signatures,
command dispatch tables and revision comparisons. Reproduce it with:

```sh
python3 tools/ps2_basic/inspect_esdi_firmware.py \
  --rom-directory /path/to/extracted/microcode \
  --bios-directory /path/to/extracted/bios \
  --diagnostic /path/to/ESDI.DGS \
  --output /tmp/esdi-static-audit.json
```

The script is entirely offline. Its annotations are conclusions of this audit;
the byte checks make their source locations reproducible, not self-proving.

### Why 16h occurs

All offsets below are in the 0004 microcode image; external RAM banks are
selected through P2, so locations such as 3Dh are per-context, not global host
memory addresses.

1. Initialization at **0179h** calls **0630h**, which reads P1.0 or P1.1 according
   to the selected drive. Carry clear branches around the configuration request.
   The same helper supplies the live Command Complete bit in Get Device Status.
2. Once that gate passes, initialization calls **0F25h** at **01A2h**. It issues
   seven serial ESDI Request Configuration words through **0F98h / 074Ah**:

   | Word | Requested information |
   |---|---|
   | 3100 | Fixed-media cylinder count |
   | 3300 | Head counts |
   | 3600 | Sectors per track |
   | 3000 | General drive/format capabilities |
   | 3700 | Intersector-gap requirements |
   | 3800 | PLO synchronization requirements |
   | 3500 | Unformatted bytes per sector |

   These are drive-interface configuration responses, not reads of a DOS
   partition table or CMOS. The response protocol is sixteen bits plus parity.
3. **074Ah** permits three transaction attempts. **07CCh** transmits the command,
   receives two bytes, and checks response parity. **0808h / 0878h** implement
   the Transfer Request/Acknowledge handshake; **08CAh** waits for Command
   Complete. Failure can therefore occur before configuration data is received.
4. **0F98h** propagates a failed transaction out of **0F25h**. On return to
   **01A5h**, carry is complemented and stored in bit 4 at banked RAM 3Dh. This
   is the validity flag subsequently tested at **2100h**.
5. At **2106h**, a clear validity flag jumps to **21A9h**, which generates error
   **16h**. Ordinary disk commands then fail without reaching their media-read
   handler. Initialization also has a bounded completion/wait path, explaining
   why a command can take a long time and still ultimately return 16h.

**Inference:** our persistent absence of Command Complete is sufficient to
explain failure to acquire configuration. We cannot prove from snapshots alone
that the signal never asserts briefly, or identify which individual serial
exchange failed if initialization did reach it. The host interface does not
expose that internal execution trace.

### What Get Device Status actually measures

At **235Fh**, the firmware copies sixteen previously saved bytes from banked RAM
67h onward into the response. At **2375h–2395h**, it refreshes Command Complete,
Selected and Ready from input helpers. It does not run a new ESDI Request
Status transaction on every host query.

Consequences:

- Ready/Selected/Command Complete observations are useful current input samples.
- Zero standard/vendor/interface-error fields do not prove a successful fresh
  exchange with the drive.
- Track 0 is explicitly an **emulated** flag in IBM's status definition. Its
  appearance is not independent proof that the heads physically moved.

The [final live status](../pc004-2026-11-30-esdi-final-signal-status/result.json)
returned drive 0 `0908 0000 1800 ...` and drive 1 `0928 0000 0100 ...`:

| Input indication | Drive 0 | Drive 1 |
|---|---:|---:|
| Ready (bit 12) | 1 | 0 |
| Selected (bit 11) | 1 | 0 |
| Seek/Command Complete (bit 8) | 0 | 1 |

Drive 1's input levels do not establish a second physical drive. Drive 0's
Ready indication is consistent with the spindle being up to speed; it does
not imply successful drive initialization or readability.

### IBM Advanced Diagnostics audit and live wrap test

The module invokes BIOS extensions, rather than a separate low-level recovery
engine. The relevant mapping in the archived BIOS is:

| BIOS AX | Adapter command | Meaning / audit disposition |
|---|---|---|
| 1C01 / 1C02 | 0612, parameter 1 / 2, drive selected | Enter/leave drive diagnostic mode; configuration gate still applies |
| 1C03 | 0612, parameter 3 | Drive read/write diagnostic; not executed |
| 1C04 | 0612, parameter 4 | Drive verify diagnostic; same prerequisite gate |
| 1C05 | 0612, parameter 5 | Drive seek diagnostic; same prerequisite gate |
| 1C06 | 06F2, parameter 6, adapter selected | Adapter interface wrap diagnostic; qualified and executed |
| 1C0D | 0614, parameter 0 | Retrieve drive diagnostic status |
| 1C0F | 06F4, parameter 0 | Retrieve adapter diagnostic status; qualified and executed |

The main x86 INT 13h table also shows that AH=12h and AH=13h are unsupported in
this BIOS, while AH=14h shares its reset/diagnostic path at 054Dh. Generic
PC/AT BIOS function lists are not evidence for additional independent tests on
this adapter. Its full drive suite also performs write operations, so it was
not booted or run wholesale.

Firmware command **12h** dispatches to **3200h**. Subfunction **6** checks that
it is addressed to the adapter and calls **0D9Bh**, the interface-wrap routine.
Unlike drive diagnostics it bypasses the drive-configuration prerequisite.
The routine performs a selection precheck before entering wrap mode. On the
path observed here it exits at **0DB9h** with code **1Eh**, before the main
loopback tests. Its exit path restores the normal port values.

The live [wrap result](../pc004-2026-11-30-esdi-adapter-wrap/result.json) was:

```text
Command: 06F2 0006
ISR: EC
Status: 07F2 0C00 0000 001E 0006 0000 0000
```

The subsequent [diagnostic status query](../pc004-2026-11-30-esdi-adapter-wrap-status/result.json)
returned the same saved detail with header 07F4 and ISR E1. E1 means the status
query succeeded; it does not turn the saved diagnostic result into a pass.

Crucially, `ESDI.DGS` at **5083h** invokes AX=1C06, and at **5095h** explicitly
accepts AL=1Eh and continues. Thus **1Eh is neither a full wrap pass nor grounds
for condemning the adapter**. The precise board-level reason that its selection
precheck takes this path has not been established by software.

IBM's remaining controller tests write/read its sector buffer via DMA with
patterns. Those are buffer/host-transfer tests, not a way around missing drive
Command Complete. They have not been ported to this runner: DMA/controller
buffer coverage remains untested, but that does not block the conclusion about
the earlier handshake prerequisite. Neither a DMA sector-reader implementation
nor a buffer test can itself supply the missing drive-interface configuration.

A [cleanup soft reset](../pc004-2026-11-30-esdi-wrap-cleanup-reset/result.json)
returned EA/0100. Every live operation restored POS 14/27 and passed a new OK
probe. BASIC remained running. No drive diagnostic mode, drive-write test,
format, CMOS write, ROM modification, or system reset was performed.

### Could newer firmware or another software command bypass this?

Revision 0007 has identical initialization at 0120h–0226h, the configuration
request sequence at 0F25h–0FACh, the validity check at 2100h, the status routine
at 235Fh–2397h, and the adapter wrap routine at 0D9Bh–0F24h. Its serial transmit
helper adds a delay after an Acknowledge timeout, so it is not globally
identical. That is not evidence it fixes this machine's persistently missing
Command Complete. No firmware replacement is justified as a demonstrated fix.

The examined dispatch table supports ordinary disk operations, information,
sector-buffer transfer, diagnostics, and formatting. It contains no general
host-to-drive serial-command passthrough. The drive read/verify/seek/header
routes and drive diagnostic entry use the initialization/configuration gate.
The useful adapter-only diagnostic found by this investigation was exercised.
Trying reserved commands or forcing a fabricated geometry/validity flag is not
a qualified recovery method. The 8031 microcode is a separate ROM from the
host-visible BIOS extension; mapping the latter does not expose the former's
GPIO or internal state for direct manipulation.

### Next discriminating evidence

**First target: the drive's 20-pin data connection, particularly Command Complete
(pin 3).** IBM's connector table identifies Selected on pin 1 and Command
Complete on pin 3; Ready arrives on the separate 34-pin control connection.
Working Ready and Selected do not prove pin 3 or every other signal works.

A visual check of connector seating/orientation/routing can be made without
resetting BASIC, provided nothing is moved live. Cable reseating, continuity
measurement and connector repair require power off. Measuring the signal with
appropriate equipment at both ends while operating could distinguish a cable
fault from a drive/adapter-side problem, but software cannot make that physical
measurement. No physical change was performed in this investigation.

The remaining alternatives include a drive that is stuck in internal startup
or recovery, a defective drive output stage, a cable/contact problem, and an
adapter input-stage fault. The evidence does not rank mechanical media damage
above those alternatives and does not establish that the data is lost.

This completes the requested software/firmware investigation to a concrete
fault boundary. It does not claim every imaginable software experiment has
been run, or that a failing component has been identified without a physical
measurement or substitution.


## Later buffer-transfer follow-up

The previously unported buffer/DMA path was subsequently implemented and tested
in the [storage follow-up](../pc004-2026-11-30-storage-followup/README.md).
The earlier “untested” statements above describe the state at this report's
original investigation; consult that follow-up for current coverage and results.
