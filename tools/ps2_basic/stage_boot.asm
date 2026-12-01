; Stage one boot sector at 20000h and return its actual RAM bytes over UART.
; No controller/media access. Caller verifies all 512 bytes before any write.
bits 16
pushf
pushad
push ds
push es
cld
call base
base:
pop si
add si,boot_data-base
push cs
pop ds
mov ax,0x2000
mov es,ax
xor di,di
mov cx,256
rep movsw
xor di,di
mov bp,512
next:
mov ah,[es:di]
mov dx,0x3fd
xor cx,cx
wait_tx:
in al,dx
test al,0x20
jnz ready
loop wait_tx
jmp done
ready:
mov dx,0x3f8
mov al,ah
out dx,al
inc di
dec bp
jnz next
done:
pop es
pop ds
popad
popf
retf
boot_data: incbin BOOT_IMAGE
%if $-boot_data != 512
%error Boot image must be exactly one sector
%endif
times 1024-($-$$) db 0
