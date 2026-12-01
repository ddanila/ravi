; PC004 authorized destructive format of ONE cylinder-zero track.
; 1.44MB MFM,18 sectors,512 bytes, fill F6. No DMA programming.
; Success leaves controller idle; timeout resets it. Always stops both motors.
; IRQ6 remains routed to original BIOS; pending completion IRQ is delivered
; after POPF, as for a normal diskette completion. No PIC/IVT changes.
bits 16
%ifndef READ_DATA
%define READ_DATA 1
%endif
%if READ_DATA != 1
%error Format payload requires non-DMA data phase
%endif
%ifndef RATE
%define RATE 0
%endif
%if RATE != 0
%error Format requires 500 kbps
%endif
%ifndef HEAD
%define HEAD 0
%endif
%if HEAD != 0 && HEAD != 1
%error Only heads 0 and 1 allowed
%endif
%ifndef POLLS
%define POLLS 3000000
%endif
%ifndef SPIN
%define SPIN 3000000
%endif
pushf
pushad
push ds
push es
cld
call base
base:
pop bx
sub bx, base
push cs
pop ds
cli
mov dx, 0x3f4
in al, dx
mov [bx+initial], al
cmp al, 0x80
jne refused
mov dx, 0x3f1
in al, dx
test al, 3
jnz refused
; Known idle drive only; never restore unsupported DOR readback FF.
mov dx, 0x3f7
mov al, RATE
out dx, al
mov dx, 0x3f2
mov al, 0x1c
out dx, al
mov dx, 0x3f0
in al, dx
mov ah, al
mov ecx, SPIN
spin:
in al, dx
xor ah, al
test ah, 4
jz no_edge
inc word [bx+index_edges]
no_edge:
mov ah, al
dec ecx
jnz spin
mov [bx+signals], al
test al, 0x10
jz track_zero
mov byte [bx+stage], 4
jmp cleanup
track_zero:
mov dx, 0x3f1
in al, dx
mov [bx+running_srb], al
; Specify 16ms head-load timing and non-DMA mode.
mov al, 3
call put
jc failed
mov al, 0xdf
call put
jc failed
mov al, 0x10 | READ_DATA
call put
jc failed
mov byte [bx+stage], 2
lea si, [bx+read_command]
mov bp, 6
command_loop:
lodsb
call put
jc failed
dec bp
jnz command_loop
lea si, [bx+ids]
xor di, di
; Non-DMA execution: send the 72 CHRN identifier bytes, no UART until done.
data_next:
mov dx, 0x3f4
mov ecx, POLLS
data_wait:
in al, dx
and al, 0xe0
cmp al, 0xc0
je data_done
cmp al, 0xa0
je data_ready
dec ecx
jnz data_wait
jmp failed
data_ready:
cmp di, 72
jae failed
inc dx
lodsb
out dx, al
inc di
inc word [bx+data_count]
jmp data_next
data_done:
lea di, [bx+result]
mov si, 7
read_result:
call get
jc failed
mov [di], al
inc di
inc byte [bx+count]
dec si
jnz read_result
call idle
jc failed
mov byte [bx+stage], 0
jmp cleanup
refused:
mov byte [bx+stage], 1
jmp report
failed:
; Abort even an incomplete command by hardware reset, bounded pulse.
mov dx, 0x3f2
mov al, 8
out dx, al
mov cx, 256
reset_wait:
in al, dx
loop reset_wait
mov al, 0x0c
out dx, al
; Consume the four reset sense-interrupt responses when available.
mov si, 4
sense:
mov al, 8
call put
jc cleanup
call get
jc cleanup
cmp al, 0x80
je cleanup
call get
jc cleanup
dec si
jnz sense
cleanup:
mov dx, 0x3f2
mov al, 0x0c
out dx, al
call idle
report:
mov dx, 0x3f4
in al, dx
mov [bx+final_msr], al
mov dx, 0x3f1
in al, dx
mov [bx+final_srb], al
lea si, [bx+packet]
mov di, packet_end-packet
send_loop:
lodsb
call tx
jc done
dec di
jnz send_loop
done:
pop es
pop ds
popad
popf
retf

idle:
mov dx, 0x3f4
mov ecx, POLLS
idle_wait:
in al, dx
cmp al, 0x80
je idle_ok
dec ecx
jnz idle_wait
stc
ret
idle_ok:
clc
ret

put:
mov ah, al
mov dx, 0x3f4
mov ecx, POLLS
put_wait:
in al, dx
and al, 0xc0
cmp al, 0x80
je put_ready
dec ecx
jnz put_wait
stc
ret
put_ready:
inc dx
mov al, ah
out dx, al
clc
ret
get:
mov dx, 0x3f4
mov ecx, POLLS
get_wait:
in al, dx
and al, 0xe0
cmp al, 0xc0
je get_ready
dec ecx
jnz get_wait
stc
ret
get_ready:
inc dx
in al, dx
clc
ret

tx:
mov ah, al
mov dx, 0x3fd
xor cx, cx
tx_wait:
in al, dx
test al, 0x20
jnz tx_ready
loop tx_wait
stc
ret
tx_ready:
mov dx, 0x3f8
mov al, ah
out dx, al
clc
ret
read_command: db 0x4d, HEAD*4, 2, 18, 0x6c, 0xf6
ids:
%assign R 1
%rep 18
db 0, HEAD, R, 2
%assign R R+1
%endrep
packet:
db 'FDF1', RATE
stage: db 3
initial: db 0
signals: db 0
count: db 0
result: times 7 db 0
final_msr: db 0
final_srb: db 0
index_edges: dw 0
running_srb: db 0
head: db HEAD
data_count: dw 0
packet_end:
%ifndef P2_MONITOR
times 1024-($-$$) db 0
%endif
