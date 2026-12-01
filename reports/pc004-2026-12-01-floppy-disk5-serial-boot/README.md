# Second serial-loader diskette (diskette #5)

The owner inserted another diskette to make a second loader copy. Its original
boot sector was read cleanly twice and backed up before writing. One DMA write
of C0/H0/R1 completed normally, with all 512 bytes transferred and terminal count
reached. Its first readback and three additional independent reads were all
CRC-clean and byte-for-byte identical to the intended loader. No retries or
formatting were needed.

The loader code matches the first installed diskette; this diskette's original
BPB bytes 11..61 were retained. Thus the whole-sector hash differs intentionally.

Installed SHA-256: `d55af87cdfe736e3c2912ed11e1e5b682c45a747e3cd3068216a49696f3ab28e`.
Original SHA-256: `0cb2ff4205ed176a2340e33d86f48df2e4a17b43b936e21d0fcdf6e7ee2051b5`.

The original is saved as original-boot.bin. Controller and DMA state checks
passed, DMA address/count/mode were restored, the head returned to cylinder zero,
and every operation passed a fresh BASIC OK probe. Motors are off and DMA
channel 2 is left masked, as documented for this diagnostic. The machine was
not rebooted; hardware boot remains untested. The diskette is ready for a boot
trial, and the original RAM receiver is still available.

Additional verification captures are the sibling disk5-dma-verify1 through
verify3 directories. No source code changed in this operation.
