; Restore a verified PC004 backup through the boot receiver, without disk I/O.
; Host supplies DATA_FILE, IDENTITY_FILE, IDS_FILE; APPLY defaults to zero.
; KIND=0: one 512-byte extended CMOS chunk, START=0/512/1024/1536.
; KIND=1: 64-byte main CMOS image. Skip read-only C/D, freeze RTC while
; restoring writable bytes, write saved B last. Snapshot clock is restored too.
; Requires normal post-boot NMI policy; leave NMI enabled, RTC index D.
; CRS1 + status(0 OK,1 guard refusal,2 verify error) + kind + START word.
; Main CMOS uses the installed IBM BIOS write sequence: OUT70, OUT71,
; then reselect the index for an independent read. Never read before writing.
; No reset or live POS changes. Only POS selectors, CMOS and UART are written.
bits 16
org 0x949
%ifndef APPLY
%define APPLY 0
%endif
%ifndef KIND
%define KIND 0
%endif
%ifndef START
%define START 0
%endif
%if KIND != 0 && KIND != 1
%error Invalid kind
%endif
%if START != 0 && START != 512 && START != 1024 && START != 1536
%error Invalid extended CMOS extent
%endif
pushf
pusha
push ds
push es
push cs
pop ds
cld
mov byte [result+4],1
mov ax,0xf000
mov es,ax
mov si,identity
mov di,0xfff0
mov cx,16
repe cmpsb
jne output
pushf
cli
in al,0x61
test al,0xc0
jnz guard_done
in al,0x92
test al,8
jnz guard_done
in al,0x94
and al,0xa0
cmp al,0xa0
jne guard_done
in al,0x96
test al,0x8f
jnz guard_done
mov si,ids
mov di,8
.slot:
mov ax,di
out 0x96,al
mov dx,0x100
in al,dx
mov ah,al
inc dx
in al,dx
xchg al,ah
mov bx,ax
xor al,al
out 0x96,al
cmp bx,[si]
jne guard_done
add si,2
inc di
cmp di,16
jb .slot
mov byte [result+4],0
%if APPLY
%if KIND == 0
in al,0x74
mov bl,al
in al,0x75
mov bh,al
push bx
mov si,data
mov di,START
mov cx,512
.extended:
mov ax,di
out 0x74,al
mov al,ah
out 0x75,al
lodsb
out 0x76,al
in al,0x76
cmp al,[si-1]
jne .extended_error
inc di
loop .extended
jmp .extended_finish
.extended_error:
mov byte [result+4],2
.extended_finish:
pop bx
mov al,bl
out 0x74,al
mov al,bh
out 0x75,al
%else
; Freeze calendar updates before changing the snapshot's date/time.
mov ah,[data+11]
or ah,0x80
mov al,0x8b
out 0x70,al
mov al,ah
out 0x71,al
xor bx,bx
.main:
cmp bl,11
jb .write
cmp bl,13
jbe .next
.write:
mov ah,[data+bx]
mov al,bl
or al,0x80
out 0x70,al
mov al,ah
out 0x71,al
mov al,bl
or al,0x80
out 0x70,al
nop
in al,0x71
cmp al,[data+bx]
jne .main_error
.next:
inc bx
cmp bx,64
jb .main
jmp .main_finish
.main_error:
mov byte [result+4],2
.main_finish:
; Never return with the RTC frozen, including the readback failure path.
mov ah,[data+11]
and ah,0x7f
mov al,0x8b
out 0x70,al
mov al,ah
out 0x71,al
mov al,0x8b
out 0x70,al
nop
in al,0x71
cmp al,[data+11]
je .unmasked
mov byte [result+4],2
.unmasked:
mov al,0x0d
out 0x70,al
in al,0x71
%endif
%endif
guard_done:
popf
output:
mov si,result
mov cx,8
.send:
lodsb
call tx
jc done
loop .send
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
result: db 'CRS1',1,KIND
dw START
identity: incbin IDENTITY_FILE
ids: incbin IDS_FILE
data: incbin DATA_FILE
%if KIND == 0
%if ($-data) != 512
%error Extended CMOS restore requires exactly 512 bytes
%endif
%else
%if ($-data) != 64
%error Main CMOS restore requires exactly 64 bytes
%endif
%endif
%if ($-$$) > 1024
%error Restore payload exceeds receiver capacity
%endif
