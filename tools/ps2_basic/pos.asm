; PC004 MCA inventory. POS1 + port94 + port96 + status + eight 8-byte POS rows.
; status 0=read, 1=refused (unexpected setup/reset state).
; Default: only port96 selection writes; no POS writes.
; ESDI_STATUS: exact PC004 inventory guard, temporary POS2/3 changes restored
; before serial output; appends 16 Basic Status samples, restored POS2/3,
; and stage status (0=sampled, FF=refused). No controller command writes.
%ifdef ESDI_STATUS
%define RESPONSE_SIZE 90
%else
%define RESPONSE_SIZE 71
%endif
bits 16
pushf
pusha
push ds
push es
push cs
pop ds
cld
call base
base:
pop bx
sub bx, base
lea di, [bx+buffer]
push ds
pop es
mov cx, RESPONSE_SIZE
mov al, 0xff
rep stosb
mov dword [bx+buffer], 'POS1'
pushf
cli
in al, 0x94
mov [bx+buffer+4], al
and al, 0xa0
cmp al, 0xa0
jne refused
in al, 0x96
mov [bx+buffer+5], al
test al, 0x8f
jnz refused
lea di, [bx+buffer+7]
mov ah, 8
slot:
mov al, ah
out 0x96, al
mov dx, 0x100
mov cx, 8
reg:
in al, dx
stosb
inc dx
loop reg
xor al, al
out 0x96, al
inc ah
cmp ah, 16
jb slot
mov byte [bx+buffer+6], 0
%ifdef ESDI_STATUS
; Only the exact inventoried, disabled configuration is qualified.
lea si, [bx+buffer+7]
lea di, [bx+expected]
mov cx, 64
repe cmpsb
jne captured
mov al, 15
out 0x96, al
mov dx, 0x103
mov al, 0x2f                 ; keep ROM unmapped while briefly enabling I/O
out dx, al
mov dx, 0x102
mov al, 0x15
out dx, al
xor al, al
out 0x96, al
mov dx, 0x3512              ; Basic Status only; no interrupt/status FIFO reads
lea di, [bx+buffer+71]
mov cx, 16
status_sample:
in al, dx
stosb
loop status_sample
mov al, 15
out 0x96, al
mov dx, 0x102
mov al, 0x14
out dx, al                  ; disable before restoring original ROM option
in al, dx
mov [bx+buffer+87], al
inc dx
mov al, 0x27
out dx, al
in al, dx
mov [bx+buffer+88], al
xor al, al
out 0x96, al
mov byte [bx+buffer+89], 0
%endif
jmp captured
refused:
mov byte [bx+buffer+6], 1
captured:
popf
lea si, [bx+buffer]
mov cx, RESPONSE_SIZE
block:
lodsb
call tx
jc done
loop block
done:
pop es
pop ds
popa
popf
retf

tx:
push ax
push cx
push dx
mov dx, 0x3fd
xor cx, cx
wait_tx:
in al, dx
test al, 0x20
jnz ready_tx
loop wait_tx
pop dx
pop cx
pop ax
stc
ret
ready_tx:
pop dx
pop cx
pop ax
push dx
mov dx, 0x3f8
out dx, al
pop dx
clc
ret
%ifdef ESDI_STATUS
expected:
db 0xff,0xfc,0xfe,0xff,0xfe,0xff,0xff,0xff
times 48 db 0xff
db 0xff,0xdd,0x14,0x27,0xff,0xff,0xff,0xff
%endif
buffer:
times RESPONSE_SIZE db 0
%ifndef P2_MONITOR
times 1024-($-$$) db 0
%endif
