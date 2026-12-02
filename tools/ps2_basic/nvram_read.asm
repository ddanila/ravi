; Read the Model 80's 2 KiB extended CMOS, without touching RTC/NMI ports.
; Output NVR1 + 2048 bytes. No writes to the data port (76h).
; Save/restore the address selector around each read, with IRQs inhibited.
bits 16
pushf
pusha
mov al,'N'
call tx
jc done
mov al,'V'
call tx
jc done
mov al,'R'
call tx
jc done
mov al,'1'
call tx
jc done
xor si,si
next:
pushf
cli
in al,0x74
mov bl,al
in al,0x75
mov bh,al
mov ax,si
out 0x74,al
mov al,ah
out 0x75,al
in al,0x76
mov ah,al
mov al,bl
out 0x74,al
mov al,bh
out 0x75,al
mov al,ah
popf
call tx
jc done
inc si
cmp si,2048
jb next
done:
popa
popf
retf
tx:
push ax
push cx
push dx
mov dx,0x3fd
xor cx,cx
.wait:
in al,dx
test al,0x20
jnz .ready
loop .wait
pop dx
pop cx
pop ax
stc
ret
.ready:
pop dx
pop cx
pop ax
push dx
mov dx,0x3f8
out dx,al
pop dx
clc
ret
