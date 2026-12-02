; PC004 bounded ESDI completion, information, reset, and read-path probes.
; Guard disabled inventory; DMA variant requires other installed cards disabled.
; ROM stays unmapped; POS restored on all exits.
; QUERY=0 consumes/acknowledges pending status; SOFT_RESET adds an E4 reset.
; QUERY=1 selects information commands, one-block Read Verify, or read probes.
; Readiness probes keep DMA off; qualified buffer transfers use DMA channel 5.
; WAIT_PENDING extends polling of an already outstanding command.
%ifndef BUFFER_BLOCKS
%define BUFFER_BLOCKS 1
%endif
%if BUFFER_BLOCKS < 1 || BUFFER_BLOCKS > 32
%error Buffer extent outside IBM diagnostic maximum
%endif
%ifndef BUFFER_OUTPUT
%define BUFFER_OUTPUT 1
%endif
%ifndef BUFFER_DMA
%define BUFFER_DMA 0
%endif
%if BUFFER_DMA < 0 || BUFFER_DMA > 2
%error Invalid DMA buffer mode
%endif
%ifndef READ_PROBE
%define READ_PROBE 0
%endif
%if BUFFER_DMA && READ_PROBE != 3
%error DMA is restricted to the adapter buffer
%endif
%ifndef NONDATA_CMD
%define NONDATA_CMD 3
%endif
%if NONDATA_CMD != 3 && NONDATA_CMD != 5 && NONDATA_CMD != 11
%error Only Read Verify, Seek, and Translate RBA permitted
%endif
%ifndef ADAPTER_ONLY
%define ADAPTER_ONLY 0
%endif
%if READ_PROBE < 0 || READ_PROBE > 3
%error Invalid read probe
%endif
%ifndef READ_VERIFY
%define READ_VERIFY 0
%endif
%ifndef QUERY
%define QUERY 0
%endif
%ifndef INFO_CMD
%define INFO_CMD 9
%endif
%if INFO_CMD != 8 && INFO_CMD != 9 && INFO_CMD != 18 && INFO_CMD != 20
%error Unqualified information/diagnostic command
%endif
%if (INFO_CMD == 18 || INFO_CMD == 20) && !ADAPTER_ONLY
%error Diagnostic operations are adapter-only
%endif
%ifndef WAIT_PENDING
%define WAIT_PENDING 0
%endif
%ifndef HARD_RESET
%define HARD_RESET 0
%endif
%ifndef SOFT_RESET
%define SOFT_RESET 0
%endif
%ifndef POLL_LIMIT
%define POLL_LIMIT 1000000
%endif
%ifndef TEMP_POS2
%define TEMP_POS2 0x15
%endif
%ifndef TEMP_POS3
%define TEMP_POS3 0x2f
%endif
%ifndef ROM_DUMP
%define ROM_DUMP 0
%endif
%if ROM_DUMP && (QUERY || HARD_RESET || SOFT_RESET || BUFFER_DMA || TEMP_POS3 != 0x27)
%error ROM capture only maps the original DC000 window and issues no commands
%endif
%if (TEMP_POS2 != 0x15 && TEMP_POS2 != 0x55) || (TEMP_POS3 != 0x2f && TEMP_POS3 != 0x1f && !(ROM_DUMP && TEMP_POS3 == 0x27))
%error POS experiments only vary fairness/burst; keep DMA5, primary I/O, ROM disabled
%endif
%ifndef RESET_COUNT
%define RESET_COUNT 1
%endif
%ifndef SECOND_SOFT_RESET
%define SECOND_SOFT_RESET 0
%endif
%if RESET_COUNT < 1 || RESET_COUNT > 2 || (RESET_COUNT > 1 && !HARD_RESET)
%error Reset repetition is bounded to two hardware-starting resets
%endif
%if SECOND_SOFT_RESET && RESET_COUNT != 2
%error Second soft reset requires two-reset experiment
%endif
%ifndef STRICT_HANDSHAKE
%define STRICT_HANDSHAKE 0
%endif
%ifndef BIOS_RESET_PULSE
%define BIOS_RESET_PULSE 0
%endif
%ifndef SETTLE_POLLS
%define SETTLE_POLLS 0
%endif
%ifndef DEVICE_ZERO_ONLY
%define DEVICE_ZERO_ONLY 0
%endif
%ifndef RESET_THEN_QUERY
%define RESET_THEN_QUERY 0
%endif
%ifndef TIMEOUT_ABORT
%define TIMEOUT_ABORT 0
%endif
%ifndef ENABLE_IRQ
%define ENABLE_IRQ 0
%endif
%ifndef QUERY_WAIT_MULT
%define QUERY_WAIT_MULT 20
%endif
%ifndef QUIET_SETTLE
%define QUIET_SETTLE 0
%endif
%if QUIET_SETTLE < 0 || QUIET_SETTLE > 300000000 || (QUIET_SETTLE && !TIMEOUT_ABORT)
%error Quiet settling is bounded and restricted to a configuration-only experiment
%endif
%if QUERY_WAIT_MULT < 1 || QUERY_WAIT_MULT > 60 || (QUERY_WAIT_MULT != 20 && !TIMEOUT_ABORT)
%error Extended wait is bounded and restricted to timeout-abort configuration query
%endif
%if TIMEOUT_ABORT && (!QUERY || !DEVICE_ZERO_ONLY || RESET_THEN_QUERY || READ_PROBE || READ_VERIFY || ADAPTER_ONLY || INFO_CMD != 9)
%error Timeout abort is restricted to a standalone drive-zero configuration query
%endif
%if ENABLE_IRQ && (!TIMEOUT_ABORT || BUFFER_DMA || HARD_RESET || SOFT_RESET)
%error IRQ comparison requires standalone timeout-abort configuration query
%endif
%if SETTLE_POLLS < 0 || SETTLE_POLLS > 1000000
%error Settle delay outside qualified bound
%endif
%if (SOFT_RESET || HARD_RESET) && QUERY && !RESET_THEN_QUERY
%error Combined reset/query requires explicit experiment
%endif
%if RESET_THEN_QUERY && (!QUERY || !(SOFT_RESET || HARD_RESET) || !DEVICE_ZERO_ONLY || READ_VERIFY || READ_PROBE || ADAPTER_ONLY || INFO_CMD != 9)
%error Combined reset/query is restricted to drive-zero configuration
%endif
%if BIOS_RESET_PULSE && !HARD_RESET
%error BIOS pulse requires hardware reset
%endif
bits 16
pushf
pushad
push ds
push es
push cs
pop ds
cld
call base
base:
pop bx
sub bx, base
lea di, [bx+buffer]
push ds
pop es
mov cx, 194
mov al, 0xff
rep stosb
mov dword [bx+buffer], 'ESI1'
pushf
cli
in al, 0x94
mov [bx+buffer+4], al
and al, 0xa0
cmp al, 0xa0
jne refused
in al, 0x96
mov [bx+buffer+5], al
test al, 0x8f
jnz refused
lea di, [bx+buffer+7]
mov ah, 8
slot:
mov al, ah
out 0x96, al
mov dx, 0x100
mov cx, 8
reg:
in al, dx
stosb
inc dx
loop reg
xor al, al
out 0x96, al
inc ah
cmp ah, 16
jb slot
mov byte [bx+buffer+6], 0
; Only the exact inventoried, disabled configuration is qualified.
%if BUFFER_DMA
; No other installed adapter may be enabled while taking DMA channel 5.
lea si, [bx+buffer+7]
mov cx, 7
other_slots:
cmp word [si], 0xffff
je slot_disabled
test byte [si+2], 1
jnz captured
slot_disabled:
add si, 8
loop other_slots
lea di, [bx+expected]
mov cx, 8
%else
lea si, [bx+buffer+7]
lea di, [bx+expected]
mov cx, 64
%endif
repe cmpsb
jne captured
%if ENABLE_IRQ
; Require IRQ14 already masked. Never change PIC state or install a handler.
; CPU IF remains clear until adapter output is disabled on every exit.
in al, 0xa1
mov [bx+buffer+110], al
test al, 0x40
jz captured
%endif
mov al, 15
out 0x96, al
mov dx, 0x103
mov al, TEMP_POS3            ; keep ROM unmapped while briefly enabling I/O
out dx, al
mov dx, 0x102
mov al, TEMP_POS2
out dx, al
xor al, al
out 0x96, al
%if ROM_DUMP
push ds
mov ax, 0xdc00
mov ds, ax
xor si, si
mov cx, 8192
rom_byte:
lodsb
call tx
jc rom_sent
loop rom_byte
rom_sent:
pop ds
jmp restore
%endif
lea di, [bx+buffer+71]
call completion
jc restore
%if ENABLE_IRQ
mov dx, 0x3512
mov al, 1
out dx, al
%endif
%if SOFT_RESET || HARD_RESET
%if RESET_COUNT > 1
mov bp, RESET_COUNT
reset_again:
%endif
lea di, [bx+buffer+111]
mov dx, 0x3512
mov ecx, POLL_LIMIT
reset_idle:
in al, dx
; Reset may cancel an outstanding command; still refuse Busy/CIR/IRQ/DMA.
%if HARD_RESET
; Hardware reset can clear a stalled command/Busy latch. DMA must be off.
%if SECOND_SOFT_RESET
cmp bp, 1
jne reset_hardware_idle
test al, 0xd5
jmp reset_idle_checked
reset_hardware_idle:
%endif
test al, 0x80
%if SECOND_SOFT_RESET
reset_idle_checked:
%endif
%else
test al, 0xd5
%endif
jz reset_issue
a32 loop reset_idle
mov byte [di], 2
jmp restore
reset_issue:
%if SECOND_SOFT_RESET
cmp bp, 1
jne hardware_pulse
inc dx
mov al, 0xe4
out dx, al
jmp reset_issued
hardware_pulse:
%endif
%if HARD_RESET
; PC004 16/20 MHz 386: five million IN/LOOP iterations hold reset >2 s.
; Unlike Attention reset, this activates the adapter hardware reset circuit.
; DMA and adapter IRQ stay disabled; never reset the system itself.
mov al, 0x80
out dx, al
%if BIOS_RESET_PULSE
; Match the archived IBM BIOS pulse's sixteen LOOP iterations (not wall time).
mov cx, 16
hold_reset:
loop hold_reset
%else
mov ecx, 5 * POLL_LIMIT
hold_reset:
in al, dx
a32 loop hold_reset
%endif
xor al, al
out dx, al
%else
inc dx
mov al, 0xe4
out dx, al
%endif
%if SECOND_SOFT_RESET
reset_issued:
%endif
mov dx, 0x3512
mov ecx, 20 * POLL_LIMIT
reset_wait:
in al, dx
test al, 1
jnz reset_response
a32 loop reset_wait
mov byte [di], 4
jmp restore
reset_response:
%if RESET_COUNT > 1
push bp
%endif
call completion
%if RESET_COUNT > 1
pop bp
%endif
%if RESET_THEN_QUERY || RESET_COUNT > 1
jc restore
%endif
%if RESET_COUNT > 1
dec bp
jnz reset_again
%endif
%endif
%if QUERY
%if QUIET_SETTLE
; Leave adapter enabled, with no I/O polling and no media commands, while its
; processor initializes. Loop count is not a wall-clock claim; host times it.
mov ecx, QUIET_SETTLE
quiet_settle:
a32 loop quiet_settle
%endif
%if SETTLE_POLLS
; Keep POS enabled continuously during this bounded adapter settling interval.
mov dx, 0x3512
mov ecx, SETTLE_POLLS
settle:
in al, dx
a32 loop settle
%endif
mov ah, 0
%if ADAPTER_ONLY || READ_PROBE == 3
mov ah, 0xe0
%endif
%if RESET_THEN_QUERY
lea di, [bx+buffer+151]
%else
lea di, [bx+buffer+111]
%endif
call query
%if TIMEOUT_ABORT
cmp byte [di], 4
jne restore
lea di, [bx+buffer+151]
mov dx, 0x3512
in al, dx
mov [di+1], al
; A completion that won the race must be drained, not aborted.
test al, 1
jnz completion_after_timeout
test al, 0xd4                ; refuse DMA, interrupt pending, Busy or CIR full
jnz abort_refused
inc dx
mov al, 3                   ; Abort device 0; never a media-write command
out dx, al
mov dx, 0x3512
mov ecx, 5 * POLL_LIMIT
timeout_abort_wait:
in al, dx
test al, 1
jnz completion_after_timeout
a32 loop timeout_abort_wait
mov byte [di], 4
mov [di+3], al
jmp restore
abort_refused:
mov byte [di], 2
jmp restore
completion_after_timeout:
call completion
jmp restore
%endif
%if READ_PROBE
cmp byte [di], 5
jne restore
%if BUFFER_DMA
cmp byte [di+2], 0xeb
%else
mov al, [di+2]
and al, 15
cmp al, 11
%endif
jne restore
%if BUFFER_DMA
; Channel 5 belongs to the exactly guarded, otherwise disabled adapter.
; Preserve address/count/mode. Leave this unused channel masked on exit.
lea di, [bx+dma_saved]
mov al, 0x35
out 0x18, al
in al, 0x1a
stosb
in al, 0x1a
stosb
in al, 0x1a
stosb
mov al, 0x55
out 0x18, al
in al, 0x1a
stosb
in al, 0x1a
stosb
mov al, 0x75
out 0x18, al
in al, 0x1a
stosb
mov al, 0x95
out 0x18, al
mov al, 0x25
out 0x18, al
xor al, al
out 0x1a, al
out 0x1a, al
mov al, 2
out 0x1a, al
mov al, 0x45
out 0x18, al
mov al, 0xff
out 0x1a, al
mov al, BUFFER_BLOCKS-1
out 0x1a, al
mov al, 0x75
out 0x18, al
mov al, 0x44 | (8 * (BUFFER_DMA = 1))
out 0x1a, al
mov al, 0xa5
out 0x18, al
mov dx, 0x3512
mov al, 2
out dx, al
mov ecx, 5 * POLL_LIMIT
dma_wait:
in al, dx
test al, 1
jnz dma_stop
a32 loop dma_wait
dma_stop:
xor al, al
out dx, al
mov al, 0x95
out 0x18, al
mov al, 0x55
out 0x18, al
in al, 0x1a
mov [bx+dma_count], al
in al, 0x1a
mov [bx+dma_count+1], al
lea si, [bx+dma_saved]
mov al, 0x25
out 0x18, al
lodsb
out 0x1a, al
lodsb
out 0x1a, al
lodsb
out 0x1a, al
mov al, 0x45
out 0x18, al
lodsb
out 0x1a, al
lodsb
out 0x1a, al
mov al, 0x75
out 0x18, al
lodsb
out 0x1a, al

%endif
; In probe-only mode DMA stays disabled. Wait boundedly for a
; completion, then abort the outstanding read if it cannot complete.
lea di, [bx+buffer+151]
mov dx, 0x3512
%if !BUFFER_DMA
mov ecx, POLL_LIMIT
read_completion_wait:
in al, dx
test al, 1
jnz read_completion_arrived
a32 loop read_completion_wait
%else
in al, dx
test al, 1
jnz read_completion_arrived
%endif
test al, 0x50
jnz read_abort_refused
inc dx
%if READ_PROBE == 3
mov al, 0xe3
%else
mov al, 3
%endif
out dx, al
mov dx, 0x3512
mov ecx, 5 * POLL_LIMIT
read_abort_wait:
in al, dx
test al, 1
jnz read_completion_arrived
a32 loop read_abort_wait
mov byte [di], 4
jmp restore
read_abort_refused:
mov byte [di], 2
jmp restore
read_completion_arrived:
call completion
jmp restore
%endif
jc restore
%if !READ_VERIFY && !READ_PROBE && !ADAPTER_ONLY && !DEVICE_ZERO_ONLY
mov ah, 0x20
lea di, [bx+buffer+151]
call query
%endif
%endif
restore:
%if ENABLE_IRQ
mov dx, 0x3512
xor al, al
out dx, al                  ; disable IRQ and DMA before restoring POS and IF
%endif
mov al, 15
out 0x96, al
mov dx, 0x102
mov al, 0x14
out dx, al                  ; disable before restoring original ROM option
in al, dx
mov [bx+buffer+191], al
inc dx
mov al, 0x27
out dx, al
in al, dx
mov [bx+buffer+192], al
xor al, al
out 0x96, al
mov byte [bx+buffer+193], 0
jmp captured
refused:
mov byte [bx+buffer+6], 1
captured:
popf
lea si, [bx+buffer]
mov cx, 194 + 8 * (BUFFER_DMA != 0)
block:
lodsb
call tx
jc done
loop block
%if BUFFER_DMA && BUFFER_OUTPUT
mov ax, 0x2000
mov ds, ax
xor si, si
mov cx, BUFFER_BLOCKS*512
send_sector:
lodsb
call tx
jc sector_sent
loop send_sector
sector_sent:
%endif
done:
pop es
pop ds
popad
popf
retf

%if BUFFER_DMA
tx:
mov ah, al
mov dx, 0x3fd
push cx
xor cx, cx
tx_poll:
in al, dx
test al, 0x20
jnz tx_send
loop tx_poll
pop cx
stc
ret
tx_send:
mov al, ah
mov dx, 0x3f8
out dx, al
pop cx
clc
ret
%else
tx:
push ax
push cx
push dx
mov dx, 0x3fd
xor cx, cx
wait_tx:
in al, dx
test al, 0x20
jnz ready_tx
loop wait_tx
pop dx
pop cx
pop ax
stc
ret
ready_tx:
pop dx
pop cx
pop ax
push dx
mov dx, 0x3f8
out dx, al
pop dx
clc
ret
%endif
%if QUERY
; AH selects device 0, 1, or adapter 7; all command words are compile-time fixed.
query:
mov [di+5], ah
mov dx, 0x3512
mov ecx, POLL_LIMIT
q_ready:
in al, dx
test al, 0xf5                  ; no DMA, pending interrupt, command, busy, CIR full
jz q_issue
a32 loop q_ready
mov byte [di], 2
stc
ret
q_issue:
mov [di+1], al
inc dx
mov al, ah
or al, 1
out dx, al
%if STRICT_HANDSHAKE
mov dx, 0x3512
mov ecx, POLL_LIMIT
first_word_ready:
in al, dx
test al, 0x10
jz handshake_lost
test al, 4
jz first_word_ok
a32 loop first_word_ready
jmp handshake_lost
first_word_ok:
%endif
%if READ_VERIFY || READ_PROBE
lea si, [bx+verify_command]
mov bp, 4
%if READ_PROBE >= 2
mov bp, 2
%endif
verify_word:
mov dx, 0x3512
mov ecx, POLL_LIMIT
verify_ready:
in al, dx
%if STRICT_HANDSHAKE
test al, 0x10
jz handshake_lost
%endif
test al, 4
jz verify_send
a32 loop verify_ready
mov byte [di], 3
stc
ret
verify_send:
mov dx, 0x3510
lodsw
out dx, ax
dec bp
jnz verify_word
%else
mov dx, 0x3510
mov al, ah
xor ah, ah
or ax, 0x0600 | INFO_CMD
out dx, ax
mov dx, 0x3512
mov ecx, POLL_LIMIT
q_word:
in al, dx
%if STRICT_HANDSHAKE
test al, 0x10
jz handshake_lost
%endif
test al, 4
jz q_second
a32 loop q_word
mov byte [di], 3
stc
ret
q_second:
mov dx, 0x3510
%if INFO_CMD == 18
; IBM BIOS AX=1C06 -> adapter command 06F2, subfunction 0006.
; Only the interface wrap diagnostic is qualified. No drive tests/writes.
mov ax, 6
%else
xor ax, ax
%endif
out dx, ax
%endif
mov dx, 0x3512
mov ecx, QUERY_WAIT_MULT * POLL_LIMIT
q_irq:
in al, dx
test al, 1
jnz completion
a32 loop q_irq
mov byte [di], 4
%if TIMEOUT_ABORT
mov [di+3], al               ; final BSR before abort, not an EOI sample
%endif
stc
ret
%endif
; Fixed 40-byte record. stage, initial BSR, ISR, final BSR, words, device,
; 16 status words, EOI byte, reserved. All waits and buffer sizes bounded.
%if STRICT_HANDSHAKE
handshake_lost:
mov byte [di], 8
stc
ret
%endif

completion:
mov dx, 0x3512
%if WAIT_PENDING
mov ecx, 20 * POLL_LIMIT
pending_wait:
in al, dx
mov [di+3], al
test al, 1
jnz pending_found
test al, 0x30
jz pending_found
a32 loop pending_wait
mov byte [di], 4
stc
ret
pending_found:
%else
in al, dx
%endif
mov [di+1], al
test al, 1
jz no_pending
inc dx
in al, dx
mov [di+2], al
and al, 0x0f
cmp al, 0x0b                  ; never EOI data-transfer-ready or attention-error
je unexpected
cmp al, 0x0f
je unexpected
mov dx, 0x3512
mov ecx, POLL_LIMIT
first_word:
in al, dx
test al, 8
jnz first_read
a32 loop first_word
jmp timeout
first_read:
mov dx, 0x3510
in ax, dx
mov [di+6], ax
mov byte [di+4], 1
cmp ah, 1
jb bad_count
cmp ah, 16
ja bad_count
mov si, di
add si, 8
mov bp, ax
shr bp, 8
dec bp
jz drained
next_word:
mov dx, 0x3512
mov ecx, POLL_LIMIT
word_wait:
in al, dx
test al, 8
jnz word_read
a32 loop word_wait
jmp timeout
word_read:
mov dx, 0x3510
in ax, dx
mov [si], ax
add si, 2
inc byte [di+4]
dec bp
jnz next_word
drained:
mov dx, 0x3512
mov ecx, POLL_LIMIT
ack_wait:
in al, dx
mov [di+3], al
mov ah, [di+2]
and ah, 15
cmp ah, 10                    ; reset keeps Busy set until EOI (IBM p47)
je reset_ready
test al, 0x50
jz ack
jmp ack_again
reset_ready:
test al, 0x40
jz ack
ack_again:
a32 loop ack_wait
jmp timeout
ack:
inc dx
mov al, [di+2]
and al, 0xe0
or al, 2
mov [di+38], al
out dx, al
mov byte [di], 0
clc
ret
no_pending:
mov byte [di], 1
clc
ret
unexpected:
mov byte [di], 5
stc
ret
bad_count:
mov byte [di], 6
stc
ret
timeout:
mov byte [di], 7
stc
ret
%if READ_PROBE == 1
verify_command: dw 0x4201, 1, 0, 0
%elif READ_PROBE == 2
verify_command: dw 0x0615, 1
%elif READ_PROBE == 3
verify_command: dw 0x06f0 | (BUFFER_DMA != 2), BUFFER_BLOCKS
%elif READ_VERIFY
verify_command: dw 0x4600 | NONDATA_CMD, (NONDATA_CMD = 3), 0, 0
%endif
expected:
%if !BUFFER_DMA
db 0xff,0xfc,0xfe,0xff,0xfe,0xff,0xff,0xff
times 48 db 0xff
%endif
db 0xff,0xdd,0x14,0x27,0xff,0xff,0xff,0xff
buffer:
times 194 db 0
%if BUFFER_DMA
dma_saved: times 6 db 0
dma_count: dw 0
%endif
%ifndef P2_MONITOR
times 1024-($-$$) db 0
%endif
