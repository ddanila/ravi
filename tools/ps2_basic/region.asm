; PC004-specific bounded, save/test/restore conventional-RAM test.
; 512-byte blocks; 14 passes per block. No BIOS/DOS or interrupt changes.
bits 16
%ifndef ENTRY_SEG
%define ENTRY_SEG 0x60
%endif
%ifndef START_SEG
%define START_SEG 0x2000
%endif
%ifndef END_SEG
%define END_SEG 0x2800
%endif
%if START_SEG < 0x2000 || END_SEG > 0x9c00 || END_SEG <= START_SEG
%error Outside qualified conventional-memory window
%endif
%if ((END_SEG-START_SEG) % 32) || (END_SEG-START_SEG) > 0x800
%error Require whole 512-byte blocks and at most 32 KiB per call
%endif
%ifdef P2_MONITOR
%if END_SEG > 0x7000 && START_SEG < 0x8000 || END_SEG > 0x9000
%error Region overlaps resident monitor or payload
%endif
%endif
pushf
pusha
push ds
push es
cld
call base
base:
pop bx
sub bx, base
mov ax, ds
mov dx, es
push cs
pop ds
cmp ax, ENTRY_SEG
jne refused
cmp dx, ENTRY_SEG
jne refused
mov ax, cs
cmp ax, ENTRY_SEG
jne refused
mov ax, ss
cmp ax, ENTRY_SEG
jne refused
mov ax, 0x40
mov es, ax
cmp word [es:0x13], 639
jne refused
cmp word [es:0x0e], 0x9fc0
jne refused
mov dx, START_SEG
mov bp, (END_SEG-START_SEG)/32

next_block:
; Save all 512 original bytes to the upper half of our BASIC array.
push ds
mov ds, dx
push cs
pop es
xor si, si
lea di, [bx+512]
mov cx, 256
rep movsw
pop ds
mov es, dx
push bp
lea si, [bx+patterns]
mov bp, 12
pattern_pass:
lodsb
xor di, di
mov cx, 512
rep stosb
xor di, di
mov cx, 512
pattern_check:
cmp [es:di], al
jne failed
inc di
loop pattern_check
dec bp
jnz pattern_pass

xor bp, bp
address_pass:
xor di, di
xor ax, ax
mov cx, 256
address_write:
xor ax, bp
stosw
xor ax, bp
inc ax
loop address_write
xor di, di
xor ax, ax
mov cx, 256
address_check:
xor ax, bp
cmp [es:di], ax
jne failed
xor ax, bp
add di, 2
inc ax
loop address_check
xor bp, 0xffff
jnz address_pass
xor ax, ax
jmp restore
failed:
mov ax, 1
restore:
pop bp
push ax
lea si, [bx+512]
xor di, di
mov cx, 256
rep movsw
; Verify restoration before continuing to another block.
lea si, [bx+512]
xor di, di
mov cx, 256
repe cmpsw
pop ax
jne restore_failed
test ax, ax
jnz report_failure
add dx, 32
dec bp
jnz next_block
lea si, [bx+passed]
jmp report
report_failure:
lea si, [bx+failure]
jmp report
restore_failed:
lea si, [bx+restore_error]
jmp report
refused:
lea si, [bx+refusal]
report:
lodsb
test al, al
jz done
call transmit
jc done
jmp report
done:
pop es
pop ds
popa
popf
retf

transmit:
push ax
mov dx, 0x3fd
xor cx, cx
tx_wait:
in al, dx
test al, 0x20
jnz tx_ready
loop tx_wait
pop ax
stc
ret
tx_ready:
pop ax
mov dx, 0x3f8
out dx, al
clc
ret
patterns: db 0,255,170,85,1,2,4,8,16,32,64,128
passed: db 'REGION PASS',13,10,0
failure: db 'REGION FAIL',13,10,0
restore_error: db 'RESTORE FAIL',13,10,0
refusal: db 'REGION REFUSED',13,10,0
times 512-($-$$) db 0
times 512 db 0
