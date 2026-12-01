; DOS .COM: read-only IBM ESDI INT13 comparison. Redirect stdout to a report.
; Verify the installed IRQ14 handler identifies the IBM adapter option ROM.
; DOS may legitimately wrap INT13 with a handler in conventional RAM.
; No reset, seek, format, media write, POS/CMOS write, or manual ROM entry call.
; BIOS calls use the BIOS's own timeout policy; no independent watchdog.
bits 16
org 0x100
push cs
pop ds
cld
mov dx, banner
mov ah, 9
int 0x21
xor ax, ax
mov es, ax
mov ax, [es:0x4e]
mov [rom_segment], ax
call hexword
mov dl, ':'
call character
mov ax, [es:0x4c]
call hexword
call newline
mov dx, irq_banner
mov ah, 9
int 0x21
mov ax, [es:0x1da]
mov [rom_segment], ax
call hexword
mov dl, ':'
call character
mov ax, [es:0x1d8]
call hexword
call newline
mov ax, [rom_segment]
cmp ax, 0xc000
jb refuse
cmp ax, 0xe000
jae refuse
mov es, ax
cmp word [es:0], 0xaa55
jne refuse
; Require the IBM adapter BIOS identity used by the lab, not any option ROM.
cmp dword [es:0x10], '90X8'
jne refuse
cmp word [es:0x14], '97'
jne refuse
mov si, operations
mov bp, 4
next:
mov ax, [si]
add si, 2
mov [operation], ax
push si
push bp
push ds
push cs
pop es
mov di, buffer
mov cx, 16
xor ax, ax
rep stosw
mov ax, [operation]
mov bx, buffer
xor cx, cx
mov dx, 0x80
int 0x13
pushf
push dx
push cx
push bx
push ax
push cs
pop ds
mov ax, [operation]
call hexword
mov dl, ' '
call character
pop ax
call hexword
pop ax
call hexword
pop ax
call hexword
pop ax
call hexword
pop ax
call hexword
mov si, buffer
mov cx, 16
words:
lodsw
call hexword
loop words
call newline
pop ds
pop bp
pop si
dec bp
jnz next
mov ax, 0x4c00
int 0x21
refuse:
mov dx, refused
mov ah, 9
int 0x21
mov ax, 0x4c01
int 0x21
hexword:
push ax
push bx
push cx
push dx
mov bx, ax
mov cx, 4
nibble:
rol bx, 4
mov dl, bl
and dl, 15
add dl, '0'
cmp dl, '9'
jbe emit
add dl, 7
emit:
call character
loop nibble
mov dl, ' '
call character
pop dx
pop cx
pop bx
pop ax
ret
character:
push ax
mov ah, 2
int 0x21
pop ax
ret
newline:
push dx
mov dl, 13
call character
mov dl, 10
call character
pop dx
ret
banner: db 'IBM ESDI read-only BIOS comparison',13,10,'INT13: $'
irq_banner: db 'INT76: $'
refused: db 'REFUSED: expected IBM ESDI option-ROM handler is not installed.',13,10,'$'
rom_segment: dw 0
operation: dw 0
operations: dw 0x0800, 0x1c0c, 0x1c0b, 0x1c0a
buffer: times 32 db 0
