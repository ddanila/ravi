; Set PC004 RTC via IBM INT 1Ah, then read back date/time; no disk I/O.
; All input calendar values are packed BCD; TICKS is ticks since midnight.
; Result RTC1 + date FLAGS,CX,DX + time FLAGS,CX,DX (16 bytes).
bits 16
org 0x949
pushf
pusha
push ds
push es
mov ah,5
mov cx,DATE_CX
mov dx,DATE_DX
int 0x1a
mov ah,3
mov cx,TIME_CX
mov dx,TIME_DX
int 0x1a
mov ah,1
mov cx,(TICKS >> 16)
mov dx,(TICKS & 0xffff)
int 0x1a
mov ah,4
clc
int 0x1a
pushf
pop ax
mov [cs:result+4],ax
mov [cs:result+6],cx
mov [cs:result+8],dx
mov ah,2
clc
int 0x1a
pushf
pop ax
mov [cs:result+10],ax
mov [cs:result+12],cx
mov [cs:result+14],dx
push cs
pop ds
cld
mov si,result
mov bx,16
.next:
lodsb
push ax
mov dx,0x3fd
xor cx,cx
.wait:
in al,dx
test al,0x20
jnz .ready
loop .wait
pop ax
jmp done
.ready:
pop ax
mov dx,0x3f8
out dx,al
dec bx
jnz .next
done:
pop es
pop ds
popa
popf
retf
result: db 'RTC1'
times 12 db 0
%if ($-$$) > 1024
%error Payload exceeds receiver capacity
%endif
