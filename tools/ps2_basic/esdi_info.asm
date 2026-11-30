; PC004 ESDI pending completion + optional device configuration queries.
; Exact disabled inventory guard; ROM stays unmapped; POS restored on all exits.
; QUERY=0 only consumes/acknowledges pending status; QUERY=1 adds devices 0/1.
%ifndef QUERY
%define QUERY 0
%endif
%ifndef INFO_CMD
%define INFO_CMD 9
%endif
%if INFO_CMD != 8 && INFO_CMD != 9
%error Only Get Device Status and Get Device Configuration are permitted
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
lea si, [bx+buffer+7]
lea di, [bx+expected]
mov cx, 64
repe cmpsb
jne captured
mov al, 15
out 0x96, al
mov dx, 0x103
mov al, 0x2f                 ; keep ROM unmapped while briefly enabling I/O
out dx, al
mov dx, 0x102
mov al, 0x15
out dx, al
xor al, al
out 0x96, al
lea di, [bx+buffer+71]
call completion
jc restore
%if QUERY
mov ah, 0
lea di, [bx+buffer+111]
call query
jc restore
mov ah, 0x20
lea di, [bx+buffer+151]
call query
%endif
restore:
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
mov cx, 194
block:
lodsb
call tx
jc done
loop block
done:
pop es
pop ds
popad
popf
retf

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
%if QUERY
; AH selects device 0 or 1. Only Get Device Configuration (0609h), reserved=0.
query:
mov [di+5], ah
mov dx, 0x3512
mov ecx, 1000000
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
mov dx, 0x3510
mov al, ah
xor ah, ah
or ax, 0x0600 | INFO_CMD
out dx, ax
mov dx, 0x3512
mov ecx, 1000000
q_word:
in al, dx
test al, 4
jz q_second
a32 loop q_word
mov byte [di], 3
stc
ret
q_second:
mov dx, 0x3510
xor ax, ax
out dx, ax
mov dx, 0x3512
mov ecx, 1000000
q_irq:
in al, dx
test al, 1
jnz completion
a32 loop q_irq
mov byte [di], 4
stc
ret
%endif
; Fixed 40-byte record. stage, initial BSR, ISR, final BSR, words, device,
; 16 status words, EOI byte, reserved. All waits and buffer sizes bounded.
completion:
mov dx, 0x3512
in al, dx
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
mov ecx, 1000000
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
mov ecx, 1000000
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
mov ecx, 1000000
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
expected:
db 0xff,0xfc,0xfe,0xff,0xfe,0xff,0xff,0xff
times 48 db 0xff
db 0xff,0xdd,0x14,0x27,0xff,0xff,0xff,0xff
buffer:
times 194 db 0
times 1024-($-$$) db 0
