%ifdef P2_MONITOR
%error Relocation requires explicit BASIC handoff
%endif
; PC004 only. 386 real-mode, 1024-byte BASIC upload.
; 20000..3FFFF primary low-128K snapshot, 40000..5FFFF secondary.
; 60000..603FF runner, 60400..607FF temporary IVT, 61F00..61FFF stack.
; DRY=1 copies/restores but never writes test patterns.
bits 16
%ifndef DRY
%define DRY 1
%endif
pushf
pusha
push ds
push es
cld
call source_base
source_base:
pop bx
sub bx, source_base
mov ax, ds
mov dx, es
push cs
pop ds
cmp ax, 0x60
jne early_refused
cmp dx, 0x60
jne early_refused
mov ax, cs
cmp ax, 0x60
jne early_refused
mov ax, ss
cmp ax, 0x60
jne early_refused
mov ax, 0x40
mov es, ax
cmp word [es:0x13], 639
jne early_refused
cmp word [es:0x0e], 0x9fc0
jne early_refused
; Preserve the exact saved BASIC frame and the low-memory return stub address.
mov [bx+old_sp], sp
lea ax, [bx+low_return]
mov [bx+low_pointer], ax
cli
; Read and clear DMA activity history; never change DMA programming or masks.
in al, 0x08
in al, 0xd0
mov ax, 0x6000
mov es, ax
mov si, bx
xor di, di
mov cx, 512
rep movsw
mov si, bx
xor di, di
mov cx, 512
repe cmpsw
jne early_refused
jmp 0x6000:upper_entry

early_refused:
lea si, [bx+refused_text]
call print
low_return:
pop es
pop ds
popa
popf
retf

upper_entry:
mov ax, cs
mov ss, ax
mov sp, 0x2000
mov ds, ax
xor bx, bx
sidt [old_idtr]
cmp word [old_idtr], 0x3ff
jb upper_refused
cmp dword [old_idtr+2], 0
jne upper_refused
; A private real-mode IVT leaves physical 00000..003FF entirely untouched.
xor ax, ax
mov ds, ax
mov ax, cs
mov es, ax
xor si, si
mov di, 0x400
mov cx, 512
rep movsw
mov word [es:0x408], nmi_handler
mov word [es:0x40a], 0x6000
push cs
pop ds
lidt [new_idtr]
; Abort on existing parity/channel-check/watchdog indications.
in al, 0x61
test al, 0xc0
jnz upper_refused
in al, 0x92
test al, 0x10
jnz upper_refused
mov ax, 0x2000
call snapshot
mov ax, 0x4000
call snapshot
mov ax, 0x2000
call compare
jc copy_bad
mov ax, 0x4000
call compare
jc copy_bad
; No target write is permitted after fresh DMA activity or an NMI.
in al, 0x08
mov ah, al
in al, 0xd0
or al, ah
jnz upper_refused
cmp byte [cs:nmi_seen], 0
jne upper_refused
%if DRY = 0
push cs
pop ds
mov dx, 0x50
next_block:
mov es, dx
mov si, patterns
mov bp, 12
pattern_pass:
lodsb
xor di, di
mov cx, 256
rep stosb
xor di, di
mov cx, 256
pattern_check:
cmp [es:di], al
jne pattern_bad
inc di
loop pattern_check
dec bp
jnz pattern_pass
xor bp, bp
address_pass:
xor di, di
xor ax, ax
mov cx, 128
address_write:
xor ax, bp
stosw
xor ax, bp
inc ax
loop address_write
xor di, di
xor ax, ax
mov cx, 128
address_check:
xor ax, bp
cmp [es:di], ax
jne pattern_bad
xor ax, bp
add di, 2
inc ax
loop address_check
xor bp, 0xffff
jnz address_pass
cmp byte [cs:nmi_seen], 0
jne pattern_bad
in al, 0x08
mov ah, al
in al, 0xd0
or al, ah
jnz pattern_bad
add dx, 16
cmp dx, 0x2000
jb next_block
%endif
jmp verify_backups
pattern_bad:
mov byte [cs:failed], 1
verify_backups:
mov ax, 0x2000
mov bx, 0x4000
call compare
jc backup_recovery
xor bx, bx
restore_primary:
mov ax, 0x2000
restore_selected:
mov [cs:backup_seg], ax
call restore
mov ax, [cs:backup_seg]
call compare
jc recovery
push cs
pop ds
cmp byte [nmi_seen], 0
jne nmi_result
cmp byte [failed], 0
jne failed_result
mov si, passed_text
jmp finish
failed_result:
mov si, failed_text
jmp finish
nmi_result:
; On this model, reading the arbiter clears the NMI arbitration hold.
; Do so only after original low memory has been restored and verified.
in al, 0x90
mov si, nmi_text
jmp finish
copy_bad:
mov si, copy_text
jmp finish
upper_refused:
mov si, refused_text
finish:
push cs
pop ds
call print
cmp byte [nmi_seen], 0
je finish_idt
in al, 0x90
finish_idt:
lidt [old_idtr]
mov ax, 0x60
mov ss, ax
mov sp, [cs:old_sp]
jmp far [cs:low_pointer]

recovery:
; Never enter BASIC after a failed restoration. R retries primary; S secondary.
push cs
pop ds
mov byte [failed], 1
mov si, recovery_text
call print
jmp recovery_wait
backup_recovery:
push cs
pop ds
xor bx, bx
mov byte [failed], 1
mov si, backup_text
call print
recovery_wait:
mov dx, 0x3fd
in al, dx
test al, 1
jz recovery_wait
mov dx, 0x3f8
in al, dx
cmp al, 'R'
je restore_primary
cmp al, 'S'
jne recovery_wait
mov ax, 0x4000
jmp restore_selected

snapshot:
; AX is destination segment. No low-memory stack is in use.
mov es, ax
xor ax, ax
mov ds, ax
xor si, si
xor di, di
mov cx, 0x8000
rep movsw
mov ax, es
add ax, 0x1000
mov es, ax
mov ax, 0x1000
mov ds, ax
xor si, si
xor di, di
mov cx, 0x8000
rep movsw
ret

restore:
; Never write the IVT/BDA (00000..004FF).
mov ds, ax
xor ax, ax
mov es, ax
mov si, 0x500
mov di, si
mov cx, 0x7d80
rep movsw
mov ax, ds
add ax, 0x1000
mov ds, ax
mov ax, 0x1000
mov es, ax
xor si, si
xor di, di
mov cx, 0x8000
rep movsw
ret

compare:
; Compare only the restorable area, not asynchronous BIOS data below 00500.
; BX supplies the comparison target segment (0 for low RAM, 4000 for mirror).
mov ds, ax
mov es, bx
mov si, 0x500
mov di, si
mov cx, 0x7d80
repe cmpsw
jne compare_bad
mov ax, ds
add ax, 0x1000
mov ds, ax
mov ax, bx
add ax, 0x1000
mov es, ax
xor si, si
xor di, di
mov cx, 0x8000
repe cmpsw
jne compare_bad
clc
ret
compare_bad:
stc
ret

nmi_handler:
mov byte [cs:nmi_seen], 1
iret

print:
lodsb
test al, al
jz print_done
push ax
mov dx, 0x3fd
xor cx, cx
tx_wait:
in al, dx
test al, 0x20
jnz tx_ready
loop tx_wait
pop ax
ret
tx_ready:
pop ax
mov dx, 0x3f8
out dx, al
jmp print
print_done:
ret

old_sp: dw 0
low_pointer: dw 0, 0x60
old_idtr: dw 0
dd 0
new_idtr: dw 0x3ff
dd 0x60400
backup_seg: dw 0x2000
nmi_seen: db 0
failed: db 0
patterns: db 0,255,170,85,1,2,4,8,16,32,64,128
%if DRY
passed_text: db 'LOW DRY PASS',13,10,0
%else
passed_text: db 'LOW TEST PASS',13,10,0
%endif
failed_text: db 'LOW TEST FAIL RESTORED',13,10,0
nmi_text: db 'LOW NMI RESTORED',13,10,0
refused_text: db 'LOW REFUSED',13,10,0
copy_text: db 'LOW COPY FAIL',13,10,0
recovery_text: db 'LOW RESTORE FAIL: R/S',13,10,0
backup_text: db 'LOW BACKUP FAIL: R/S',13,10,0
%ifndef P2_MONITOR
times 1024-($-$$) db 0
%endif
