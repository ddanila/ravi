; NASM flat binary, position independent, called FAR by ROM BASIC.
; No DOS, BIOS, memory writes or interrupt changes. Bounded UART waits.
bits 16
pushf
pusha
%macro send 1
    mov dx, 0x3fd
    xor cx, cx
%%wait:
    in al, dx
    test al, 0x20
    jnz %%ready
    loop %%wait
    jmp done
%%ready:
    mov dx, 0x3f8
    mov al, %1
    out dx, al
%endmacro
send 'O'
send 'K'
send 13
send 10
done:
popa
popf
retf
