; Read-only RDI1 diagnostic: IDTR (6), ports 61/92/08/D0 (4), upper runner (1024).
bits 16
pushf
pusha
push ds
push es
cld
call base
base:
pop bx
sub bx, base
push cs
pop ds
sidt [bx+1000]
%macro byte 1
mov al, %1
call tx
jc done
%endmacro
byte 'R'
byte 'D'
byte 'I'
byte '1'
lea si, [bx+1000]
mov cx, 6
call block
jc done
%macro port 1
in al, %1
call tx
jc done
%endmacro
port 0x61
port 0x92
port 0x08
port 0xd0
mov ax, 0x6000
mov ds, ax
xor si, si
mov cx, 1024
call block
done:
pop es
pop ds
popa
popf
retf
block:
lodsb
call tx
jc block_done
loop block
block_done:
ret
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
%ifndef P2_MONITOR
times 1024-($-$$) db 0
%endif
