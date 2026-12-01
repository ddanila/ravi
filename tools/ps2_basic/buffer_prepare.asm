; Fill map-qualified scratch at 20000, up to 32 blocks (ending at 23FFF).
; Constant, address, inverse-address, byte-cycle or legacy incrementing patterns.
; No hardware writes except UART. Embedded restoration remains one block only.
bits 16
%ifndef BUFFER_BLOCKS
%define BUFFER_BLOCKS 1
%endif
%if BUFFER_BLOCKS < 1 || BUFFER_BLOCKS > 32
%error Invalid buffer size
%endif
%ifndef PATTERN_MODE
%define PATTERN_MODE 0
%endif
%if PATTERN_MODE < 0 || PATTERN_MODE > 4
%error Invalid pattern mode
%endif
%ifndef PATTERN
%define PATTERN 0xa500
%endif
%if PATTERN < 0 || PATTERN > 0xffff
%error Unqualified pattern
%endif
pushf
pushad
push ds
push es
cld
mov ax, 0x2000
mov es, ax
xor di, di
mov cx, BUFFER_BLOCKS*256
%ifdef RESTORE_BUFFER
push cs
pop ds
call source_base
source_base:
pop si
add si, original-source_base
rep movsw
%else
%if PATTERN_MODE == 4
mov cx, BUFFER_BLOCKS*512
mov al, 1
fill:
stosb
inc al
jnz byte_nonzero
inc al
byte_nonzero:
loop fill
%else
%if PATTERN_MODE == 2
xor ax, ax
%elif PATTERN_MODE == 3
mov ax, 0xffff
%else
mov ax, PATTERN
%endif
fill:
stosw
%if PATTERN_MODE == 0 || PATTERN_MODE == 2
inc ax
%elif PATTERN_MODE == 3
dec ax
%endif
loop fill
%endif
%endif
call base
base:
pop si
add si, message-base
push cs
pop ds
mov bp, 6
next:
lodsb
mov ah, al
mov dx, 0x3fd
xor cx, cx
wait_tx:
in al, dx
test al, 0x20
jnz ready
loop wait_tx
jmp done
ready:
mov al, ah
mov dx, 0x3f8
out dx, al
dec bp
jnz next
done:
pop es
pop ds
popad
popf
retf
message: db 'PREP',13,10
%ifdef RESTORE_BUFFER
original: incbin RESTORE_BUFFER
%if BUFFER_BLOCKS != 1 || ($-original) != 512
%error Restore buffer must be exactly 512 bytes
%endif
%endif
%ifndef P2_MONITOR
times 1024-($-$$) db 0
%endif
