; CPU1: status, completed, loop count, unroll count, six start/end BIOS ticks.
; Time alternate AAM/AAD streams; no timer/PIC/IVT writes or interrupt masking.
bits 16
%ifndef LOOPCOUNT
%define LOOPCOUNT 65535
%endif
%ifndef WAITLIMIT
%define WAITLIMIT 1000000
%endif
%ifndef DIVISION
%define DIVISION 0
%endif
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
mov bp,sp
test word [ss:bp+36],0x200
jz rejected
in al,0x21
test al,1
jnz rejected
mov ax,0x40
mov es,ax
lea di,[bx+samples]
mov bp,3
round:
%macro measure 1
mov edx,[es:0x6c]
mov ecx,WAITLIMIT
%%align:
mov eax,[es:0x6c]
cmp eax,edx
jne %%start
dec ecx
jnz %%align
mov byte [bx+status],2
jmp send
%%start:
mov [di],eax
mov cx,LOOPCOUNT
%if DIVISION
xor edx,edx
mov eax,1
mov esi,1
%else
xor ax,ax
%endif
%%body:
%if DIVISION
times 32 %1
%else
times 48 %1
%endif
loop %%body
mov eax,[es:0x6c]
mov [di+4],eax
add di,8
inc byte [bx+completed]
%endmacro
%if DIVISION
measure {div si}
measure {div esi}
%else
measure aam
measure aad
%endif
dec bp
jnz round
jmp send
rejected:
mov byte [bx+status],1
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
packet:
%if DIVISION
db 'CPU2'
%else
db 'CPU1'
%endif
status: db 0
completed: db 0
dw LOOPCOUNT
%if DIVISION
dw 32
%else
dw 48
%endif
samples: times 6 dd 0,0
packet_end:
%ifndef P2_MONITOR
times 1024-($-$$) db 0
%endif
