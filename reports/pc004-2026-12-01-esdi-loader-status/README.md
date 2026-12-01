# HDD queries after successful diskette-loader boot

The owner requested another HDD query. No HDD writes, format, DMA transfers,
controller resets, or CMOS changes were issued. Both live query payloads were
byte-identical to their previously qualified BASIC-session versions.

The first attempt was withheld before controller access by the host map guard:
post-boot IVT entries EC, ED, EE, F7, FC, FE point into upper conventional RAM.
The host had applied the RAM-test scratch exclusion to register-only commands.
`validate_map` now accepts explicit scratch regions, with its original broad
exclusion unchanged by default. ESDI non-DMA commands use an empty scratch list
because the inspected payload uses only its local data/stack. Buffer-DMA modes
retain the full guard. No vectors were modified. Six map tests and 43 ESDI tests
passed, including a test that RAM tests still reject these vectors and that
register-only operation still checks segment layout.

The actual configuration query captured the adapter's pending boot-time reset
completion EA/0100 (no self-test error), then returned:

- Device 0: ISR 0C, `0709 0C00 1816 0141 0000 0000 C3C4`.
- Device 1: ISR 2C, `0729 0C00 0110 0141 0000 0000 C3C4`.

These match the original November 30 configuration results exactly. Device 0
is ready/selected but reports error 16: No Device Configuration Information
(Error Reading Information). Device 1 reports error 10: Device Not Ready.
These are failure blocks, not disk geometry.

Get Device Status then succeeded as a command for both device numbers but
retained 1816 and 0110 respectively. All additional interface/vendor status
words were zero. There is no newly available geometry or HDD sector data.
This does not isolate a particular drive, cable, or controller hardware fault.

Both queries restored POS2/POS3 to 14/27, completed EOI, and passed fresh OK
probes through the diskette-loaded receiver. It remains ready for further work.
See the sibling esdi-loader-config capture and this directory's result.json.
