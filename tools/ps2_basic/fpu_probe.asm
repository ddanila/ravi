; Read-only 386/387 presence/status probe. No WAIT, initialization or CR0 writes.
bits 16
pushf
pushad
push ds
push es
push cs
pop ds
cld
call base
base:
pop bx
sub bx,base
mov eax,cr0
mov [bx+cr0_value],eax
mov ax,0x40
mov es,ax
mov ax,[es:0x10]
mov [bx+equipment],ax
test byte [bx+cr0_value],0x0c
jnz send
fnstsw [bx+status]
fnstcw [bx+control]
send:
lea si,[bx+packet]
mov bp,packet_end-packet
next:
lodsb
mov ah,al
mov dx,0x3fd
xor cx,cx
wait_tx:
in al,dx
test al,0x20
jnz ready
loop wait_tx
jmp done
ready:
mov al,ah
mov dx,0x3f8
out dx,al
dec bp
jnz next
done:
pop es
pop ds
popad
popf
retf
packet: db 'FPU0'
cr0_value: dd 0
equipment: dw 0
status: dw 0xa55a
control: dw 0xa55a
packet_end:
%ifndef P2_MONITOR
times 1024-($-$$) db 0
%endif
