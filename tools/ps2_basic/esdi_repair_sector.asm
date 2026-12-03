; PC004-only single-sector compare/patch/write/readback, no retries.
; Expected full sector embedded. APPLY=0 checks only; APPLY=1 repairs.
; Host must validate scratch 20000..201ff and disk identity before use.
bits 16
org 0x949
%if LBA != 38 && LBA != 46 && LBA != 49
%error Only the three qualified boot-repair sectors are permitted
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
jne output
cmp dword [es:0x1d8],0xdc0009f4
jne output
mov ax,0xdc00
mov es,ax
cmp word [es:0],0xaa55
jne output
cmp byte [es:2],0x10
jne output
cmp dword [es:0x10],'90X8'
jne output
cmp word [es:0x14],'97'
jne output
xor bx,bx
xor al,al
mov cx,8192
.sum:
add al,[es:bx]
inc bx
loop .sum
test al,al
jnz output
mov byte [status],3
call read_sector
jc output
call compare
je matched
mov byte [status],2
jmp output
matched:
%if APPLY
; Patch the embedded expected bytes, then copy full sector to BIOS buffer.
%if LBA == 49
mov byte [expected+32],'M'
%else
mov si,fat_patch
mov di,expected
mov cx,16
push ds
pop es
rep movsb
%endif
mov ax,0x2000
mov es,ax
xor di,di
mov si,expected
mov cx,256
rep movsw
mov byte [status],4
mov ax,0x0301
call disk
jc output
mov byte [status],3
call read_sector
jc output
call compare
je matched_after
mov byte [status],5
jmp output
matched_after:
%endif
mov byte [status],0
output:
push cs
pop ds
cld
mov si,result
mov cx,8
call block
jc done
mov ax,0x2000
mov ds,ax
xor si,si
mov cx,512
call block
done:
pop es
pop ds
popa
popf
retf
read_sector:
mov ax,0x0201
disk:
mov dx,0x2000
mov es,dx
xor bx,bx
mov cx,(LBA % 32)+1
mov dx,((LBA / 32) << 8)|0x80
int 0x13
mov [cs:last_ax],ax
pushf
pop ax
mov [cs:last_flags],ax
push cs
pop ds
cld
test byte [last_flags],1
jnz .failed
cmp byte [last_ax+1],0
jne .failed
clc
ret
.failed:
stc
ret
compare:
mov ax,0x2000
mov es,ax
xor di,di
mov si,expected
mov cx,256
repe cmpsw
ret
block:
lodsb
push ax
push cx
mov dx,0x3fd
xor cx,cx
.wait:
in al,dx
test al,0x20
jnz .ready
loop .wait
pop cx
pop ax
stc
ret
.ready:
pop cx
pop ax
mov dx,0x3f8
out dx,al
loop block
clc
ret
result: db 'RP'
status: db 1
 db APPLY
last_ax: dw 0
last_flags: dw 0
fat_patch: db 0xcf,0x6a,0xad,0xe6,0x6a,0xaf,0x06,0x6b,0xb1,0x26,0x6b,0xb3,0x46,0x6b,0xff,0x6f
expected: incbin EXPECTED
%if ($-expected) != 512
%error Expected sector must be 512 bytes
%endif
%if ($-$$) > 1024
%error Repair payload exceeds receiver capacity
%endif
