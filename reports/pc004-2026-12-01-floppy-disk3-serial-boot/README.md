# Third diskette: write-protection refusal, original sector unchanged

Owner inserted another diskette and authorized retries, noting first access can
fail. Initial boot read and the installer's independent preimage read both
succeeded on their first attempts, returning identical standard 1.44 MB BPBs.

The new boot receiver was built against this disk's own BPB and staged with
exact RAM echo verification. The single write command returned
`40 02 00 00 00 01 02`: ST1 not-writable, zero bytes accepted. No successful
physical write was claimed. A subsequent read passed CRC and matched the
original 512-byte sector exactly. The motor was stopped, position restored,
and separate BASIC OK probes passed. Owner was asked to check/close the sliding
write-protect hole before any further installation attempt.

`result.json` correctly records unsuccessful installation; `readback_verified`
means matching the intended new loader, so is false here. The original boot
sector is unchanged. Current source installer permits up to three read attempts
only after a complete response, successful return probe, and no position
restoration failure. Serial framing errors stop without retries. Writes remain
single-shot. Tests cover a third-attempt successful preimage and immediate stop
on subprocess/framing failure before any serial write.
