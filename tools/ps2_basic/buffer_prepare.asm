; Fill only the already map-qualified 20000..201FF scratch page.
; A500..A5FF or 5A00..5AFF, little-endian words. No hardware writes except UART.
bits 16
%ifndef PATTERN
%define PATTERN 0xa500
%endif
%if PATTERN != 0xa500 && PATTERN != 0x5a00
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
mov cx, 256
%ifdef RESTORE_BUFFER
push cs
pop ds
call source_base
source_base:
pop si
add si, original-source_base
rep movsw
%else
mov ax, PATTERN
fill:
stosw
inc ax
loop fill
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
%if ($-original) != 512
%error Restore buffer must be exactly 512 bytes
%endif
%endif
times 1024-($-$$) db 0
