; PC004 RAVI boot receiver ABI only: 0060:0949, FAR return.
; One allowlisted read-only BIOS operation. No reset, seek, write or format.
; Uses 20000..201ff as scratch; host must qualify current map first.
; BIOS owns the timeout: no independent watchdog or forced recovery.
bits 16
org 0x949
%ifndef OPERATION
%define OPERATION 0x0800
%endif
%if OPERATION != 0x0800 && OPERATION != 0x1c0c && OPERATION != 0x1c0b && OPERATION != 0x1c0a && OPERATION != 0x0201
%error Only read-only operations are allowed
%endif
pushf
pusha
push ds
push es
push cs
pop ds
cld
xor ax,ax
mov es,ax
cmp dword [es:0x4c],0xdc0004ae
jne refuse
cmp dword [es:0x1d8],0xdc0009f4
jne refuse
mov ax,0xdc00
mov es,ax
cmp word [es:0],0xaa55
jne refuse
cmp byte [es:2],0x10
jne refuse
cmp dword [es:0x10],'90X8'
jne refuse
cmp word [es:0x14],'97'
jne refuse
; Check full ROM checksum before calling its installed interrupt service.
xor bx,bx
xor al,al
mov cx,8192
.sum:
add al,[es:bx]
inc bx
loop .sum
test al,al
jnz refuse
mov ax,0x2000
mov es,ax
xor di,di
mov ax,0xa5a5
mov cx,256
rep stosw
mov si,started
mov cx,4
call block
jc done
mov ax,0x2000
mov es,ax
xor bx,bx
xor di,di
mov dx,0x80
%if OPERATION == 0x0201
mov cx,1                    ; cylinder 0, head 0, sector 1, one sector
%else
xor cx,cx
%endif
mov ax,OPERATION
int 0x13
; CS overrides do not rely on BIOS preserving DS, ES or BP.
mov [cs:result_ax],ax
mov [cs:result_bx],bx
mov [cs:result_cx],cx
mov [cs:result_dx],dx
mov [cs:result_es],es
mov [cs:result_di],di
pushf
pop ax
mov [cs:result_flags],ax
push cs
pop ds
cld
mov si,result
mov cx,22
call block
jc done
mov ax,0x2000
mov ds,ax
xor si,si
mov cx,512
call block
jmp done
refuse:
mov si,rejected
mov cx,4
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
jc .end
loop block
.end:
ret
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
started: db 'BG', OPERATION & 255, OPERATION >> 8
rejected: db 'NO13'
result: db 'BI01',0,0
dw OPERATION
result_flags: dw 0
result_ax: dw 0
result_bx: dw 0
result_cx: dw 0
result_dx: dw 0
result_es: dw 0
result_di: dw 0
