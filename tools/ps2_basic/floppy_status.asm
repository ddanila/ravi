; Read-only PS/2 floppy snapshot. No command/data FIFO reads or FDC writes.
; FDS1 followed by 16 samples: SRA, SRB, DOR, MSR, rate/change.
; Sampling is separated by serial transmission, not a calibrated interval.
bits 16
pushf
pusha
mov al, 'F'
call tx
jc done
mov al, 'D'
call tx
jc done
mov al, 'S'
call tx
jc done
mov al, '1'
call tx
jc done
mov si, 16
sample:
mov dx, 0x3f0
in al, dx
call tx
jc done
inc dx
in al, dx
call tx
jc done
inc dx
in al, dx
call tx
jc done
mov dx, 0x3f4
in al, dx
call tx
jc done
mov dx, 0x3f7
in al, dx
call tx
jc done
dec si
jnz sample
done:
popa
popf
retf

tx:
push ax
push cx
push dx
mov dx, 0x3fd
xor cx, cx
wait_tx:
in al, dx
test al, 0x20
jnz ready
loop wait_tx
pop dx
pop cx
pop ax
stc
ret
ready:
pop dx
pop cx
pop ax
push dx
mov dx, 0x3f8
out dx, al
pop dx
clc
ret
%ifndef P2_MONITOR
times 1024-($-$$) db 0
%endif
