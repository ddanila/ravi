; Copy and compare a qualified 16KiB buffer snapshot within safe scratch RAM.
; SAVE=1: 20000..23FFF -> 24000..27FFF; SAVE=0 reverses the copy.
bits 16
%ifndef SAVE
%define SAVE 1
%endif
%if SAVE != 0 && SAVE != 1
%error Invalid copy direction
%endif
pushf
pushad
push ds
push es
cld
call base
base:
pop bx
sub bx, base
mov ax, 0x2000 + (0x400 * (SAVE = 0))
mov ds, ax
mov ax, 0x2000 + (0x400 * (SAVE = 1))
mov es, ax
xor si, si
xor di, di
mov cx, 8192
rep movsw
xor si, si
xor di, di
mov cx, 8192
repe cmpsw
push cs
pop ds
setne byte [bx+result]
lea si, [bx+packet]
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
packet: db 'BCP1', SAVE
result: db 0xff
%ifndef P2_MONITOR
times 1024-($-$$) db 0
%endif
