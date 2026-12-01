; Legacy BASIC far-call ABI. Bounds checked before touching reserved memory.
bits 16
%ifndef IMAGE_SIZE
%error IMAGE_SIZE required
%endif
%ifndef IMAGE_CRC
%error IMAGE_CRC required
%endif
%if IMAGE_SIZE > 32768 || IMAGE_SIZE < 1
%error Invalid monitor image extent
%endif
pushfd
pushad
push ds
push es
cld
mov ax,cs
cmp ax,0x60
jne done
mov ax,ds
cmp ax,0x60
jne done
mov ax,ss
cmp ax,0x60
jne done
xor ax,ax
mov es,ax
cmp word [es:0x413],624
jb done
mov ax,[es:0x40e]
cmp ax,0x9c00
jb done
; No interrupt may already target the reserved region.
xor si,si
mov cx,256
check_ivt:
movzx eax,word [es:si+2]
shl eax,4
movzx edx,word [es:si]
add eax,edx
cmp eax,0x20000
jb ivt_ok
cmp eax,0x9c000
jb done
ivt_ok:
add si,4
loop check_ivt
mov ax,0x9000
mov es,ax
mov al,'L'
call tx
mov al,'D'
call tx
mov al,'R'
call tx
mov al,'1'
call tx
xor di,di
mov bp,IMAGE_SIZE
receive:
mov dx,0x3fd
mov ecx,4000000
wait_rx:
in al,dx
test al,1
jnz got
a32 loop wait_rx
jmp done
got:
mov dx,0x3f8
in al,dx
stosb
call tx
dec bp
jnz receive
push ds
mov ax,0x9000
mov ds,ax
xor si,si
mov cx,IMAGE_SIZE
mov bx,0xffff
crc_byte:
lodsb
xor bh,al
mov dl,8
crc_bit:
shl bx,1
jnc no_poly
xor bx,0x1021
no_poly:
dec dl
jnz crc_bit
loop crc_byte
pop ds
cmp bx,IMAGE_CRC
jne done
mov al,'R'
call tx
mov al,'D'
call tx
mov al,'Y'
call tx
mov al,'1'
call tx
call 0x9000:0
done:
pop es
pop ds
popad
popfd
retf
; Preserve all caller state; never wait forever for UART.
tx:
push ax
push cx
push dx
mov ah,al
mov dx,0x3fd
xor cx,cx
.txwait:
in al,dx
test al,0x20
jnz .ready
loop .txwait
jmp .out
.ready:
mov dx,0x3f8
mov al,ah
out dx,al
.out:
pop dx
pop cx
pop ax
ret
times 1024-($-$$) db 0
