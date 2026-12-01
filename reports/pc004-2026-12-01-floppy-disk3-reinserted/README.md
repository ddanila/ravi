# Third diskette after reinsertion: writable status, data did not change

Owner confirmed the sliding write-protect hole was already closed and reinserted
the diskette. Retried the same restricted C0/H0/R1 loader installation once.

Fresh preimage read passed CRC and exactly matched the backed-up original.
The staged loader RAM bytes were verified. This time Write Data accepted all
512 bytes and returned `40 80 00 00 00 01 02` (expected EOT termination), with
successful position restoration and a separate OK probe. Unlike the preceding
attempt, there was no not-writable status.

Physical readback passed CRC but was **byte-for-byte identical to the original
boot sector**, SHA-256
`6c66fd339dc6b5bfaac80a1afb4dd35879f3e4a8e14c50bf8682b9ab7b7fdb9c`.
The intended receiver SHA-256 was
`d942e5c6bca28bd37f192576531d5e9ab6a7ad8fcd6e885579c3ea0c2cbf45d4`.
Thus no loader installation is claimed, and no recovery write was necessary.

Three subsequent read-only Sense Drive Status / Read ID audits each returned
ST3=30h: ready and track zero, write-protect bit clear. All Read IDs succeeded.
All operations ended with motors off and fresh BASIC OK responses.

Reinsertion changed the observed write-protection response, but the write did
not persist despite controller completion. This supports investigating the
drive/sensor/cable/write path; it does not conclusively localize the fault or
exclude every possible controller/program interaction. Do not open the sliding
write-protect hole to enable writes: closed is the writable position.
