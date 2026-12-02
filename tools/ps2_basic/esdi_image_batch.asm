; Read-only PC004 BIOS imaging payload, called FAR at 2400:0000.
; Fixed logical geometry 70 cylinders, 64 heads, 32 sectors. 512-byte sectors.
; Buffer 50000..5ffff, code 24000..247ff; host validates map before upload.
; Only INT13 AH=02 reads; no reset, write, format, or configuration operations.
; HDR1 header + RLE stream; CRC32/ISO-HDLC protects uncompressed data.
; FF + uint16 run length + byte encodes runs; other bytes are literals.
bits 16
org 0
%ifndef START_LBA
%define START_LBA 0
%endif
%ifndef SECTORS
%define SECTORS 128
%endif
%if START_LBA < 0 || START_LBA % 32 || SECTORS < 32 || SECTORS > 128 || SECTORS % 32 || START_LBA+SECTORS > 143360
%error Invalid disk extent
%endif
pushf
pushad
push ds
push es
push cs
pop ds
cld
mov byte [status],1
xor ax,ax
mov es,ax
cmp dword [es:0x4c],0xdc0004ae
jne prepare_error
cmp dword [es:0x1d8],0xdc0009f4
jne prepare_error
mov ax,0xdc00
mov es,ax
cmp word [es:0],0xaa55
jne prepare_error
cmp byte [es:2],0x10
jne prepare_error
cmp dword [es:0x10],'90X8'
jne prepare_error
cmp word [es:0x14],'97'
jne prepare_error
xor bx,bx
xor al,al
mov cx,8192
.romsum:
add al,[es:bx]
inc bx
loop .romsum
test al,al
jnz prepare_error
mov byte [status],0
prepare_error:
mov ax,0x5000
mov es,ax
xor di,di
mov ax,0xa5a5
mov cx,SECTORS*256
rep stosw
cmp byte [status],0
jne output
mov word [track],START_LBA/32
mov word [offset],0
mov byte [remaining],SECTORS/32
.read:
mov ax,[track]
mov dh,al
and dh,63
shr ax,6
mov ch,al
mov cl,1
mov dl,0x80
mov bx,[offset]
mov ax,0x5000
mov es,ax
mov ax,0x0220
int 0x13
mov [cs:bios_ax],ax
pushf
pop ax
mov [cs:bios_flags],ax
push cs
pop ds
cld
test ax,1
jnz disk_error
cmp byte [bios_ax+1],0
jne disk_error
add word [offset],16384
inc word [track]
dec byte [remaining]
jnz .read
jmp output
disk_error:
mov byte [status],2
output:
; Generate the reflected CRC32 lookup table in our own code block.
xor ebx,ebx
.table:
mov eax,ebx
mov cx,8
.bit:
shr eax,1
jnc .nextbit
xor eax,0xedb88320
.nextbit:
loop .bit
mov [table+ebx*4],eax
inc ebx
cmp ebx,256
jb .table
mov ax,0x5000
mov ds,ax
xor si,si
mov ecx,SECTORS*512
mov eax,0xffffffff
.crc:
movzx edx,byte [si]
xor dl,al
shr eax,8
xor eax,[cs:table+edx*4]
inc si
dec ecx
jnz .crc
not eax
mov [cs:crc],eax
mov byte [cs:emit_mode],0
mov dword [cs:encoded_length],0
call compress
push cs
pop ds
mov si,header
mov ecx,24
call block
jc done
mov ax,0x5000
mov ds,ax
mov byte [cs:emit_mode],1
call compress
done:
pop es
pop ds
popad
popf
retf
compress:
xor esi,esi
mov ecx,SECTORS*512
.run:
mov al,[esi]
mov [cs:run_value],al
mov ebx,1
.scan:
cmp ebx,ecx
jae .found
cmp ebx,65535
jae .found
cmp al,[esi+ebx]
jne .found
inc ebx
jmp .scan
.found:
cmp al,0xff
je .token
cmp ebx,4
jae .token
mov ebx,1
call emit
jc .end
jmp .advance
.token:
mov al,0xff
call emit
jc .end
mov al,bl
call emit
jc .end
mov al,bh
call emit
jc .end
mov al,[cs:run_value]
call emit
jc .end
.advance:
add esi,ebx
sub ecx,ebx
jnz .run
clc
.end:
ret
emit:
cmp byte [cs:emit_mode],0
jne tx
inc dword [cs:encoded_length]
clc
ret
block:
lodsb
call tx
jc .end
dec ecx
jnz block
.end:
ret
tx:
push ax
push cx
push dx
mov ah,al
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
mov dx,0x3f8
mov al,ah
out dx,al
pop dx
pop cx
pop ax
clc
ret
header: db 'HDR1'
dd START_LBA
dw SECTORS
status: db 1,0
bios_ax: dw 0
bios_flags: dw 0
crc: dd 0
encoded_length: dd 0
emit_mode: db 0
run_value: db 0
track: dw 0
offset: dw 0
remaining: db 0
table: times 1024 db 0
%if ($-$$)>2048
%error Payload exceeds fast code block
%endif
