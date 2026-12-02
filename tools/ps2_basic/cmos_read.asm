; PC004 normal post-boot RAVI: capture all 64 RTC/CMOS bytes.
; C641, port61, port92, status (0=OK,1=parity latch pending), reserved,
; 16 BIOS identity bytes at FFFF0, then 64 CMOS bytes.
; IBM sequence: each OUT 70h immediately followed by IN 71h. NMI masked
; during capture; finish at status D with NMI enabled (normal POST policy).
; Port70's NMI bit is write-only: do NOT pretend to save it by reading 70h.
; Reading RTC status C acknowledges pending RTC flags. No CMOS data writes.
bits 16
org 0x949
pushf
pusha
push ds
push es
push cs
pop ds
push cs
pop es
cld
mov di,buffer
mov cx,88
mov al,0xff
rep stosb
mov dword [buffer],'C641'
mov byte [buffer+7],0
in al,0x61
mov [buffer+4],al
in al,0x92
mov [buffer+5],al
mov ax,0xf000
mov es,ax
mov si,0xfff0
mov di,buffer+8
mov cx,16
.identity:
mov al,[es:si]
mov [di],al
inc si
inc di
loop .identity
pushf
cli
in al,0x61
test al,0xc0
jnz .refused
xor bx,bx
mov di,buffer+24
.read:
mov al,bl
or al,0x80
out 0x70,al
in al,0x71
mov [di],al
inc di
inc bx
cmp bx,64
jb .read
mov al,0x0d
out 0x70,al
in al,0x71
mov byte [buffer+6],0
jmp .captured
.refused:
mov byte [buffer+6],1
.captured:
popf
mov si,buffer
mov cx,88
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
buffer: times 88 db 0
