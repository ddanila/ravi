; PC004 386 real-mode: bounded MFM Read ID or contiguous sectors.
; Optional verified positioning always attempts return to track zero.
; Default: no DMA transfer or media write; scratch 20000..223FF.
; WRITE_BOOT opts into C0/H0/R1; WRITE_TRACK opts into one full DMA track.
; BATCH_TRACKS=1..6 uses staged data/readback at 30000..3D7FF, writes and
; compares adjacent tracks before cleanup, and requires a 2048-byte code slot.
; Success leaves controller idle; timeout resets it. Always stops both motors.
; IRQ6 remains routed to original BIOS; pending completion IRQ is delivered
; after POPF, as for a normal diskette completion. No PIC/IVT changes.
bits 16
%ifndef BATCH_TRACKS
%define BATCH_TRACKS 0
%endif
%ifndef POSITION
%define POSITION 0
%endif
%ifndef CYLINDER
%define CYLINDER 0
%endif
%if CYLINDER < 0 || CYLINDER > 79
%error Cylinder outside 80-track disk
%endif
%if CYLINDER && !POSITION
%error Nonzero cylinder requires verified positioning
%endif
%ifndef AUDIT
%define AUDIT 0
%endif
%ifndef READ_DATA
%define READ_DATA 0
%endif
%ifndef WRITE_BOOT
%define WRITE_BOOT 0
%endif
%ifndef WRITE_TRACK
%define WRITE_TRACK 0
%endif
%define WRITE_DATA (WRITE_BOOT || WRITE_TRACK)
%ifndef DMA_TRANSFER
%define DMA_TRANSFER 0
%endif
%ifndef FORMAT_TRACK
%define FORMAT_TRACK 0
%endif
%if WRITE_BOOT != 0 && WRITE_BOOT != 1
%error WRITE_BOOT must be zero or one
%endif
%if DMA_TRANSFER && (!READ_DATA || !POSITION)
%error DMA_TRANSFER requires positioned sector operation
%endif
%if READ_DATA != 0 && READ_DATA != 1
%error READ_DATA must be zero or one
%endif
%if AUDIT && READ_DATA
%error Audit is restricted to Read ID
%endif
%ifndef SECTOR
%define SECTOR 5
%endif
%if SECTOR < 1 || SECTOR > 18
%error Sector outside standard 1.44MB track
%endif
%ifndef SECTORS
%define SECTORS 1
%endif
%if SECTORS < 1 || SECTOR+SECTORS-1 > 18
%error Read range outside standard 1.44MB track
%endif
%if FORMAT_TRACK
%define DATA_BYTES 72
%else
%define DATA_BYTES (512*SECTORS)
%endif
%ifndef RATE
%define RATE 0
%endif
%if RATE != 0 && RATE != 2
%error Only 500 or 250 kbps allowed
%endif
%ifndef HEAD
%define HEAD 0
%endif
%if HEAD != 0 && HEAD != 1
%error Only heads 0 and 1 allowed
%endif
%if WRITE_BOOT && (!READ_DATA || HEAD != 0 || CYLINDER != 0 || SECTOR != 1 || SECTORS != 1 || !POSITION)
%error Boot writes require positioned C0 H0 R1, one sector only
%endif
%if WRITE_TRACK && (WRITE_BOOT || !DMA_TRANSFER || !READ_DATA || !POSITION || SECTOR != 1 || SECTORS != 18 || RATE != 0)
%error Track writes require positioned 18-sector 500kbps DMA operation
%endif
%if FORMAT_TRACK && (!DMA_TRANSFER || !READ_DATA || !POSITION || WRITE_DATA || RATE != 0)
%error Format requires positioned 500kbps DMA operation
%endif
%if BATCH_TRACKS && (!WRITE_TRACK || FORMAT_TRACK || HEAD != 0 || BATCH_TRACKS < 1 || BATCH_TRACKS > 6 || CYLINDER*2+BATCH_TRACKS > 160)
%error Batches require 1..6 full tracks starting at head zero within the disk
%endif
%ifndef HEAD_LOAD
%define HEAD_LOAD 0x10
%endif
%if HEAD_LOAD != 0x10 && HEAD_LOAD != 0xfe
%error Unsupported head load timing
%endif
%ifndef POLLS
%define POLLS 3000000
%endif
%ifndef SPIN
%define SPIN 3000000
%endif
%ifndef SEEK_SPIN
%define SEEK_SPIN SPIN
%endif
%ifndef SEEK_RETRIES
%define SEEK_RETRIES 8
%endif
%if SEEK_SPIN < 1 || SEEK_RETRIES < 1 || SEEK_RETRIES > 65535
%error Invalid seek polling bounds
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
%if READ_DATA
mov ax, 0x2000
mov es, ax
%if !WRITE_DATA
xor di, di
%if FORMAT_TRACK
mov cx, 18
mov ah, 1
format_ids:
mov al, CYLINDER
stosb
mov al, HEAD
stosb
mov al, ah
stosb
mov al, 2
stosb
inc ah
loop format_ids
%else
xor ax, ax
mov cx, DATA_BYTES/2
rep stosw
%endif
%endif
%endif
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
mov dx, 0x3f1
in al, dx
mov [bx+running_srb], al
; Specify conservative head-load timing (16ms at 500k,32ms at250k), DMA
; mode. Read ID has no data-transfer phase and cannot issue DMA requests.
mov al, 3
call put
jc failed
%if POSITION
mov al, 0x8f ; conservative stepping for positioning
%else
mov al, 0xdf
%endif
call put
jc failed
%if AUDIT
mov al, 0xfe ; 254ms head-load time at 500kbps, DMA mode for Read ID
%else
mov al, HEAD_LOAD | (READ_DATA && !DMA_TRANSFER)
%endif
call put
jc failed
%if POSITION
; Recalibrate twice: an 8272 can stop after 77 steps, short of cylinder 79.
; Both commands are bounded; the second must confirm track zero.
call recalibrate
call recalibrate
mov [bx+position_result], ax
jc failed
mov al, 0x0f
call put
jc failed
xor al, al
call put
jc failed
mov al, CYLINDER
call put
jc failed
call seek_completion
mov [bx+position_result+2], ax
jc failed
cmp ah, CYLINDER
jne failed
%endif
%if AUDIT
; Read instantaneous drive status using the independently documented command.
mov al, 4
call put
jc failed
mov al, HEAD*4
call put
jc failed
call get
jc failed
mov [bx+audit_st3], al
call idle
jc failed
mov dx, 0x3f0
in al, dx
mov [bx+audit_sense_sra], al
%endif
batch_command:
mov byte [bx+count], 0
mov byte [bx+stage], 2
%if READ_DATA
%if DMA_TRANSFER
call dma_prepare
%endif
lea si, [bx+read_command]
%if FORMAT_TRACK
mov bp, 6
%else
mov bp, 9
%endif
command_loop:
lodsb
call put
jc failed
dec bp
jnz command_loop
%if !DMA_TRANSFER
xor di, di
; Non-DMA execution: poll and consume bytes directly, no UART until done.
data_next:
mov dx, 0x3f4
mov ecx, POLLS
data_wait:
in al, dx
and al, 0xe0
cmp al, 0xc0
je data_done
%if WRITE_DATA
cmp al, 0xa0
%else
cmp al, 0xe0
%endif
je data_ready
dec ecx
jnz data_wait
jmp failed
data_ready:
cmp di, DATA_BYTES
jae failed
inc dx
%if WRITE_DATA
mov al, [es:di]
out dx, al
inc di
%else
in al, dx
stosb
%endif
inc word [bx+data_count]
jmp data_next
data_done:
%endif
%else
mov al, 0x4a
call put
jc failed
mov al, HEAD*4
call put
jc failed
%if AUDIT
mov dx, 0x3f0
in al, dx
mov [bx+audit_command_sra], al
mov [bx+audit_previous], al
mov byte [bx+audit_active], 1
%endif
%endif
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
%if AUDIT
mov byte [bx+audit_active], 0
%endif
%if BATCH_TRACKS
; Every command must complete successfully and consume the full DMA count.
mov al,[bx+result]
and al,0xf8
jnz failed
cmp word [bx+result+1],0
jne failed
mov al,0x52
out 0x18,al
in al,0x1a
mov ah,al
in al,0x1a
cmp ax,0xffff
jne failed
cmp byte [bx+batch_phase],0
jne batch_read_done
mov byte [bx+batch_phase],1
mov byte [bx+read_command],0x46
jmp batch_command
batch_read_done:
; Compare actual readback against the uploaded image, then retain actual bytes.
push ds
mov ax,0x3000
mov ds,ax
mov si,[cs:bx+batch_offset]
xor di,di
mov cx,DATA_BYTES/2
repe cmpsw
pop ds
jne failed
push ds
push es
mov ax,0x2000
mov ds,ax
mov ax,0x3000
mov es,ax
xor si,si
mov di,[cs:bx+batch_offset]
mov cx,DATA_BYTES/2
rep movsw
pop es
pop ds
inc byte [bx+batch_verified]
cmp byte [bx+batch_verified],BATCH_TRACKS
je batch_complete
add word [bx+batch_offset],DATA_BYTES
mov byte [bx+batch_phase],0
mov byte [bx+read_command],0x45
xor byte [bx+read_command+1],4
xor byte [bx+read_command+3],1
jnz batch_command
inc byte [bx+read_command+2]
mov al,0x0f
call put
jc failed
xor al,al
call put
jc failed
mov al,[bx+read_command+2]
call put
jc failed
call seek_completion
jc failed
cmp ah,[bx+read_command+2]
jne failed
jmp batch_command
batch_complete:
%endif
mov byte [bx+stage], 0
jmp cleanup
refused:
mov byte [bx+stage], 1
jmp report
failed:
%if AUDIT
mov byte [bx+audit_active], 0
%endif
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
%if DMA_TRANSFER
cmp byte [bx+dma_active], 0
je dma_clean
call dma_restore
dma_clean:
%endif
%if POSITION
mov dx, 0x3f2
mov al, 0x1c
out dx, al
mov ecx, SPIN
restore_spin:
in al, dx
dec ecx
jnz restore_spin
; Also recover physical position after a reset (which loses the FDC PCN).
; A pair of recalibrations covers all 80 tracks without trusting that PCN.
call recalibrate
call recalibrate
mov [bx+position_result+4], ax
setc byte [bx+restore_failed]
%endif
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
%if READ_DATA
; Refusal never initialized scratch; transmit zeros rather than arbitrary RAM.
xor si, si
%if BATCH_TRACKS
mov ax,0x3000
mov es,ax
mov di,DATA_BYTES*BATCH_TRACKS
%else
mov di, DATA_BYTES
%endif
send_data:
xor al, al
cmp byte [bx+stage], 1
je send_byte
mov al, [es:si]
send_byte:
call tx
jc done
inc si
dec di
jnz send_data
%endif
done:
pop es
pop ds
popad
popf
retf

%if POSITION
recalibrate:
mov al, 7
call put
jc position_bad
xor al, al
call put
jc position_bad
call seek_completion
jc position_bad
test ah, ah
jnz position_bad
clc
ret
position_bad:
stc
ret

seek_completion:
; Poll SIS for ST0/PCN with a bounded delay and retry budget.
; The image writer uses shorter polls with the same aggregate wait budget.
; No dependence on IRQ delivery (interrupts remain disabled).
mov bp, SEEK_RETRIES
seek_retry:
mov dx, 0x3f4
mov ecx, SEEK_SPIN
seek_settle:
in al, dx
dec ecx
jnz seek_settle
mov al, 8
call put
jc position_bad
call get
jc position_bad
cmp al, 0x80
je seek_again
mov [bx+seek_st0], al
call get
jc position_bad
mov ah, al
mov al, [bx+seek_st0]
; Ignore queued reset/ready-change events, but reject seek errors.
test al, 0x20
jz seek_again
push ax
and al, 0xfc
cmp al, 0x20
pop ax
jne position_bad
clc
ret
seek_again:
dec bp
jnz seek_retry
jmp position_bad
%endif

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
%if AUDIT || DMA_TRANSFER
call audit_delay
%endif
clc
ret
get:
mov dx, 0x3f4
mov ecx, POLLS
get_wait:
%if AUDIT
cmp byte [bx+audit_active], 0
je audit_skip
mov dx, 0x3f0
in al, dx
or [bx+audit_or], al
and [bx+audit_and], al
mov ah, [bx+audit_previous]
xor ah, al
test ah, 4
jz audit_no_edge
inc word [bx+audit_edges]
audit_no_edge:
mov [bx+audit_previous], al
mov dx, 0x3f4
audit_skip:
%endif
in al, dx
%if AUDIT
mov [bx+audit_msr], al
%endif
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
%if AUDIT || DMA_TRANSFER
call audit_delay
%endif
clc
ret

%if AUDIT || DMA_TRANSFER
audit_delay:
push ax
push cx
push dx
mov dx, 0x3f4
mov cx, 128
audit_delay_loop:
in al, dx
loop audit_delay_loop
pop dx
pop cx
pop ax
ret
%endif

%if DMA_TRANSFER
; PS/2 Type-1 extended DMA access. Save channel 2 address/count/mode.
; Leave channel 2 masked on exit: an idle BIOS disk call reprograms/unmasks it.
; Do not read DMA status (that would clear other channels' latched status).
dma_snapshot:
mov al, 0x32
out 0x18, al
mov cx, 3
dma_address:
in al, 0x1a
mov [di], al
inc di
loop dma_address
mov al, 0x52
out 0x18, al
in al, 0x1a
mov [di], al
inc di
in al, 0x1a
mov [di], al
inc di
mov al, 0x72
out 0x18, al
in al, 0x1a
mov [di], al
ret
dma_prepare:
mov al, 0x92
out 0x18, al
%if BATCH_TRACKS
cmp byte [bx+dma_active],0
jne batch_dma_saved
%endif
lea di, [bx+dma_before]
call dma_snapshot
%if BATCH_TRACKS
batch_dma_saved:
%endif
mov byte [bx+dma_active], 1
; Same compatibility programming as E000:0D71 in installed BIOS.
%if BATCH_TRACKS
mov al,0x4a
cmp byte [bx+batch_phase],0
je batch_dma_mode
mov al,0x46
batch_dma_mode:
%else
mov al, 0x46 + (WRITE_DATA || FORMAT_TRACK)*4
%endif
out 0x0c, al
out 0x0b, al
%if BATCH_TRACKS
xor ax,ax
cmp byte [bx+batch_phase],0
jne batch_dma_address
mov ax,[bx+batch_offset]
batch_dma_address:
out 0x04,al
mov al,ah
out 0x04,al
mov al,2
cmp byte [bx+batch_phase],0
jne batch_dma_page
mov al,3
batch_dma_page:
out 0x81,al
%else
xor al, al
out 0x04, al
out 0x04, al
mov al, 2
out 0x81, al
%endif
mov ax, DATA_BYTES-1
out 0x05, al
mov al, ah
out 0x05, al
mov al, 2
out 0x0a, al
ret
dma_restore:
; FDC is finished or reset before this point, so no outstanding DRQ.
mov al, 0x92
out 0x18, al
mov al, 0x52
out 0x18, al
in al, 0x1a
mov ah, al
in al, 0x1a
xchg al, ah
mov [bx+dma_remaining], ax
mov dx, DATA_BYTES-1
sub dx, ax
mov [bx+data_count], dx
lea si, [bx+dma_before]
mov al, 0x22
out 0x18, al
mov cx, 3
dma_restore_address:
lodsb
out 0x1a, al
loop dma_restore_address
mov al, 0x42
out 0x18, al
lodsb
out 0x1a, al
lodsb
out 0x1a, al
mov al, 0x72
out 0x18, al
lodsb
out 0x1a, al
lea di, [bx+dma_after]
call dma_snapshot
ret
%endif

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
%if FORMAT_TRACK
read_command: db 0x4d, HEAD*4, 2, 18, 0x6c, 0xf6
%else
read_command: db 0x46-WRITE_DATA, HEAD*4, CYLINDER, HEAD, SECTOR, 2
%if DMA_TRANSFER
db 18, 0x1b, 0xff
%else
db SECTOR+SECTORS-1, 0x1b, 0xff
%endif
%endif
packet:
%if BATCH_TRACKS
db 'FDB1', RATE
%elif FORMAT_TRACK
db 'FDF2', RATE
%elif WRITE_TRACK
db 'FDW2', RATE
%elif WRITE_BOOT
db 'FDW1', RATE
%elif READ_DATA
db 'FDR1', RATE
%else
db 'FDI1', RATE
%endif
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
%if READ_DATA
data_count: dw 0
%endif
%if AUDIT
audit_st3: db 0
audit_sense_sra: db 0
audit_command_sra: db 0
audit_or: db 0
audit_and: db 0xff
audit_msr: db 0
audit_edges: dw 0
%endif
%if POSITION
position_result: times 6 db 0xff
restore_failed: db 0xff
%endif
%if DMA_TRANSFER
dma_before: times 6 db 0
dma_after: times 6 db 0
dma_remaining: dw 0
dma_active: db 0
%endif
%if BATCH_TRACKS
batch_verified: db 0
db BATCH_TRACKS
%endif
packet_end:
%if BATCH_TRACKS
batch_phase: db 0
batch_offset: dw 0
%endif
%if POSITION
seek_st0: db 0
%endif
%if AUDIT
audit_active: db 0
audit_previous: db 0
%endif
%ifndef P2_MONITOR
times (1024*(1+(BATCH_TRACKS>0)))-($-$$) db 0
%endif
