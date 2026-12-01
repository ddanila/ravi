; Single-sector PC004 boot receiver. NASM: -DORIGINAL_BOOT='"file.bin"'.
; Preserves FAT12 BPB/extended BPB; REFSTAMP signature at offsets 8..10.
; Relocates to 0060:0000 and provides the existing 1024-byte/G/far-call ABI.
bits 16
org 0
jmp short boot
nop
db 'RAVI ',0x20,0x33,0x79
incbin ORIGINAL_BOOT,11,51
boot:
cli
xor ax,ax
mov ss,ax
mov sp,0x7c00
mov ds,ax
mov ax,0x60
mov es,ax
cld
mov si,0x7c00
xor di,di
mov cx,256
rep movsw
jmp 0x60:resident
resident:
mov ax,cs
mov ds,ax
mov es,ax
mov ss,ax
mov sp,0xfff8
sti
; COM1 9600 8N1, no UART interrupts, DTR/RTS asserted.
mov dx,0x3fb
mov al,0x80
out dx,al
mov dx,0x3f8
mov al,12
out dx,al
inc dx
xor al,al
out dx,al
mov dx,0x3fb
mov al,3
out dx,al
mov dx,0x3f9
xor al,al
out dx,al
mov dx,0x3fc
mov al,3
out dx,al
mov si,message
.print:
lodsb
test al,al
jz receive_block
mov ah,0x0e
mov bx,7
int 0x10
jmp .print
receive_block:
cld
mov di,0x949
mov bp,1024
.byte:
call rx
jc receive_block
stosb
mov al,[di-1]                 ; echo actual destination RAM
call tx
jc receive_block
dec bp
jnz .byte
call rx
jc receive_block
cmp al,'G'
jne receive_block
call 0x60:0x949
jmp receive_block
rx:
mov dx,0x3fd
mov ecx,4000000
.wait:
in al,dx
test al,1
jnz .ready
dec ecx
jnz .wait
stc
ret
.ready:
mov dx,0x3f8
in al,dx
clc
ret
tx:
mov ah,al
mov dx,0x3fd
xor cx,cx
.wait:
in al,dx
test al,0x20
jnz .ready
loop .wait
stc
ret
.ready:
mov dx,0x3f8
mov al,ah
out dx,al
clc
ret
message: db 13,10,'RAVI COM1 9600 ready',13,10,0
times 510-($-$$) db 0
dw 0xaa55
