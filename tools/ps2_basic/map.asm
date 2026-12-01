; Read-only snapshot: MAP1, six LE words (CS DS ES SS SP entry offset),
; 256 BDA bytes at 0040:0000, then 1024 IVT bytes at 0000:0000.
bits 16
pushf
pusha
push ds
push es
mov bp, sp
cld
call base
base:
pop bx
sub bx, base
%macro byte 1
    mov al, %1
    call transmit
    jc done
%endmacro
%macro word 1
    mov ax, %1
    call transmit_word
    jc done
%endmacro
byte 'M'
byte 'A'
byte 'P'
byte '1'
word cs
word [ss:bp+2]
word [ss:bp]
word ss
lea ax, [bp+22]
call transmit_word
jc done
word bx
mov ax, 0x40
mov ds, ax
xor si, si
mov cx, 256
call block
jc done
xor ax, ax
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
call transmit
jc block_done
loop block
block_done:
ret

transmit_word:
push ax
call transmit
pop ax
jc word_done
mov al, ah
call transmit
word_done:
ret

transmit:
push ax
push cx
push dx
mov dx, 0x3fd
xor cx, cx
tx_wait:
in al, dx
test al, 0x20
jnz tx_ready
loop tx_wait
pop dx
pop cx
pop ax
stc
ret
tx_ready:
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
