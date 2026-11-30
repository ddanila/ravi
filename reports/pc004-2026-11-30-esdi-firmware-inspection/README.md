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
