; Temporary COM1 faster echo test. Always restores 9600 and returns FAR.
; Requires the existing 9600 8N1 receiver, BIOS timer ticks and a 386.
bits 16
%ifndef DIVISOR
%define DIVISOR 3
%endif
%if DIVISOR < 1 || DIVISOR > 3
%error Unsupported test divisor
%endif
pushf
pushad
push es
xor ax,ax
mov es,ax
sti
mov ebp,[es:0x46c]
mov al,DIVISOR
call baud
xor bx,bx
mov si,4096
.next:
mov ecx,10000000
.rx:
mov eax,[es:0x46c]
sub eax,ebp
cmp eax,182
jae failed
mov dx,0x3fd
in al,dx
mov ah,al
and ah,0x1e
or bl,ah
test al,1
jnz .got
dec ecx
jnz .rx
jmp failed
.got:
mov dx,0x3f8
in al,dx
call tx
jc failed
dec si
jnz .next
jmp restore
failed:
mov bh,1
restore:
; Wait boundedly for the last high-speed byte to finish transmission.
mov ecx,1000000
mov dx,0x3fd
.drain:
in al,dx
test al,0x40
jnz .delay
dec ecx
jnz .drain
.delay:
; Give the host four timer ticks to return to 9600.
mov ebp,[es:0x46c]
mov ecx,10000000
.tick:
mov eax,[es:0x46c]
sub eax,ebp
cmp eax,4
jae .slow
dec ecx
jnz .tick
.slow:
mov al,12
call baud
mov al,'B'
call tx
mov al,'T'
call tx
mov al,bl
call tx
mov al,bh
call tx
pop es
popad
popf
retf
baud:
mov ah,al
mov dx,0x3fb
mov al,0x80
out dx,al
mov dx,0x3f8
mov al,ah
out dx,al
inc dx
xor al,al
out dx,al
mov dx,0x3fb
mov al,3
out dx,al
ret
tx:
mov ah,al
mov dx,0x3fd
mov ecx,1000000
.wait:
in al,dx
test al,0x20
jnz .ready
dec ecx
jnz .wait
stc
ret
.ready:
mov dx,0x3f8
mov al,ah
out dx,al
clc
ret
