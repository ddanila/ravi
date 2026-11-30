; Bounded test of ONLY the upper 512 bytes of the 1024-byte BASIC array.
; Position independent FAR-call entry, no DOS/BIOS or interrupt changes.
bits 16
pushf
pusha
push ds
push es
push cs
pop ds
push cs
pop es
cld
call base
base:
pop bx
sub bx, base

; Twelve complete write/read passes: 00 FF AA 55 and walking one bits.
lea si, [bx+patterns]
mov bp, 12
pattern_pass:
lodsb
lea di, [bx+512]
mov cx, 512
rep stosb
lea di, [bx+512]
mov cx, 512
pattern_check:
cmp [di], al
jne failed
inc di
loop pattern_check
dec bp
jnz pattern_pass

; Word indices and their inverses distinguish all 256 scratch words.
xor bp, bp
address_pass:
lea di, [bx+512]
xor dx, dx
mov cx, 256
address_write:
mov ax, dx
xor ax, bp
stosw
inc dx
loop address_write
lea di, [bx+512]
xor dx, dx
mov cx, 256
address_check:
mov ax, dx
xor ax, bp
cmp [di], ax
jne failed
add di, 2
inc dx
loop address_check
xor bp, 0xffff
jnz address_pass
lea si, [bx+passed]
jmp cleanup
failed:
lea si, [bx+failure]
cleanup:
; Restore the uploaded zero padding on either test outcome.
lea di, [bx+512]
xor ax, ax
mov cx, 512
rep stosb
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

patterns: db 0, 255, 170, 85, 1, 2, 4, 8, 16, 32, 64, 128
passed: db 'RAM512 PASS 14', 13, 10, 0
failure: db 'RAM512 FAIL', 13, 10, 0
; Assembly fails if executable code/data ever intrude into the scratch area.
times 512-($-$$) db 0
times 512 db 0
