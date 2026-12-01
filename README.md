# RAVI

RAVI is the reusable Python host library for Jukuravi and DOSRAVI. It shares
byte transports, integrity functions, monitor transactions and capability
contracts while preserving the existing DOS v1 and Juku monitor v2 protocols.
Target firmware, product commands and physical qualification remain in the
consumer repositories.

Python 3.10+ on POSIX hosts; runtime uses only the standard library.

```sh
python3 -m pip install -e '.[test]'
make check
python3 examples/memory_monitor.py
```

The example transfers and verifies memory at `0x8000` with 16-byte chunks on
a synthetic monitor. Its CALL increments a counter and returns `A=42`; it
does not emulate a CPU or initialize a Robotron board.

| Use case | Public interface | Implementation |
| --- | --- | --- |
| DOS files and processes | `FileTarget` | `ravi.backends.dos.client.Client` |
| Bootstrapped Juku resident monitor | `MemoryTarget` | `HostSession.as_target()` and its memory methods |
| Another byte-stream monitor v2 target | `MemoryTarget` | `MonitorTarget(transport, profile).attach()` |

Discover support through `target.target_info.capabilities`; unsupported
operations are not emulated. CALL returns an accumulator and target evidence;
EXEC retains DOS status, captured output and execution-journal behavior.

Read [architecture and ownership](docs/architecture.md),
[protocol compatibility](docs/protocols.md),
[adding a target](docs/adding-targets.md), and
[testing and dependency updates](docs/testing.md).
The [acceptance plan](docs/refactor-plan.md) records the extraction scope.

## PS/2 Model 80 ROM BASIC monitor

The [PS/2 tools](tools/ps2_basic/README.md#resident-monitor-and-automated-rehearsal-2026-12-01)
provide a CRC-framed resident monitor, 60-KiB uploads, preserving conventional and
qualified extended-memory tests, and an automated 86Box cold-boot rehearsal.
Run `python3 -m ravi.backends.ps2 --help` for the interactive serial CLI.
The existing diagnostic runners retain the BASIC backend and accept
`--backend monitor`. Linux emulator checks pass; macOS and physical PC004
qualification remain pending.

## Plain Robotron PC1715 stock-ROM bootstrap

The [1715 bench procedure](docs/robotron1715.md) provides a V.24 handshake,
raw binary upload/jump and a recoverable RAM monitor:

```sh
python3 -m ravi.backends.robotron1715.monitor_cli --port /dev/ttyUSB0 \
  --log-dir sessions/MB001-diag-01 deploy
```

Connect the three-wire RS-232 cable described in that procedure and power on
the board while the command waits. The onboard button is not the CPU reset.
No EPROM replacement or specimen ROM dump is required. This is a separate
stock-ROM protocol, not monitor API v2 or a full Robotron port of Jukuravi.
The published ROM's loader instructions pass the optional Z80 harness, and
the monitor and RAM tests ran on MB001 hardware on 2026-11-01.

## Provenance

The DOS v1 codec, transport and client were extracted from
[ddanila/dosravi](https://github.com/ddanila/dosravi) at `d09777a`.
The Juku host and monitor codec were extracted from
[ddanila/8080-cosim](https://github.com/ddanila/8080-cosim) at `4828c23a`.
Compatibility modules in both repositories retain their existing import paths
and entry points; each consumer pins this library by Git commit.

## PC1715W/M custom diagnostic ROM

The [W1 ROM monitor](docs/robotron1715w.md) fits a 2 KiB 2716, starts without
main RAM, displays status, and accepts verified serial transfers. A tested,
relocatable helper adds banked memory access and returning diagnostic snippets.
Mac/Linux CLI: `python -m ravi.backends.robotron1715w --help`.
This is separate from the plain-PC1715 stock loader; physical qualification is
pending. Emulator qualification and build instructions are in the linked guide.

W1 also provides bounded stackless `diagnose` snippets for walking data bits,
uniform RAM patterns and address aliases, with machine-readable results. Its
optional MAME runner exercises the unmodified `rt1715w` CPU/devices through a
loopback null modem; see the W1 guide for qualification and recovery limits.

The current 2 KiB W2 ROM adds serial-first stage reports, a build fingerprint,
full-ROM CRC, retained verification samples and efficient block reads. The host
still supports the preserved W1 baseline; see the guide for framing and build
requirements.

## DOS transfer reuse and diagnostics

DOS uploads compare remote size/CRC32 by default and skip matching files.
`Client.put(..., skip_existing=False)` forces a transfer for link tests.
`TransferStats.skipped` and `resumed_bytes` distinguish reuse from transferred
payload; upload throughput excludes reused bytes. Only NOT_FOUND permits a new upload
after an identity-query failure. PUT_DATA retry waits are capped at five seconds;
CRC and execution deadlines retain their configured limits. Timeout events
record elapsed time, received bytes and rejected frames, and identify the actual
command. EXEC after STARTED retains its no-retransmission guarantee.
