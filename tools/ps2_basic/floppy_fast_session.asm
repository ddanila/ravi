; Temporary 115200 session for qualified, bounded FAR-call payloads.
; Default scratch: 20000..223ff track data, 24000..243ff code.
; Batch variant: 30000..3d7ff data and 24000..247ff code.
; S + CODE_BYTES + STAGE_BYTES, each echoed from RAM; G commits.
; Every payload returns FN. X, invalid input, UART error or idle timeout
; restores 9600, emits FS, and returns to the original receiver.
bits 16
%ifndef CODE_BYTES
%define CODE_BYTES 1024
%endif
%ifndef STAGE_BYTES
%define STAGE_BYTES 9216
%endif
%ifndef STAGE_SEG
%define STAGE_SEG 0x2000
%endif
%if CODE_BYTES != 1024 && CODE_BYTES != 2048
%error Unsupported code block size
%endif
%if STAGE_BYTES != 0 && (STAGE_BYTES < 9216 || STAGE_BYTES > 55296 || STAGE_BYTES % 9216)
%error Unsupported staging block size
%endif
%if STAGE_SEG != 0x2000 && STAGE_SEG != 0x3000
%error Unsupported staging segment
%endif
%if STAGE_SEG == 0x2000 && STAGE_BYTES != 0 && STAGE_BYTES != 9216
%error Large staging blocks require segment 3000
%endif
pushf
pushad
push ds
push es
cld
xor ax,ax
mov ds,ax
sti
mov al,1
call baud
next:
call rx
jc finish
cmp al,'X'
je finish
cmp al,'S'
jne finish
call tx
jc finish
mov ax,0x2400
mov es,ax
xor di,di
mov si,CODE_BYTES
call block
jc finish
%if STAGE_BYTES != 0
mov ax,STAGE_SEG
mov es,ax
xor di,di
mov si,STAGE_BYTES
call block
jc finish
%endif
call rx
jc finish
cmp al,'G'
jne finish
call 0x2400:0
; Payload is required to preserve registers/flags and to bound all waits.
mov al,'F'
call tx
jc finish
mov al,'N'
call tx
jc finish
jmp next
block:
call rx
jc .bad
stosb
mov al,[es:di-1]
call tx
jc .bad
dec si
jnz block
clc
ret
.bad:
stc
ret
rx:
mov ebp,[0x46c]
mov ecx,10000000
.wait:
mov eax,[0x46c]
sub eax,ebp
cmp eax,182
jae .bad
mov dx,0x3fd
in al,dx
test al,0x1e
jnz .bad
test al,1
jnz .ready
dec ecx
jnz .wait
.bad:
stc
ret
.ready:
mov dx,0x3f8
in al,dx
clc
ret
finish:
mov ebp,[0x46c]
mov ecx,10000000
.delay:
mov eax,[0x46c]
sub eax,ebp
cmp eax,4
jae .slow
dec ecx
jnz .delay
.slow:
mov al,12
call baud
mov al,'F'
call tx
mov al,'S'
call tx
pop es
pop ds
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
