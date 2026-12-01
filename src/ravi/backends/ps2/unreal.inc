; Bounded 386 unreal-mode access. FS alone receives a flat limit.
; All high operations run with IRQs masked; private NMI vector records events.
; No BIOS or UART calls until normal real-mode descriptors are restored.
extended_info:
cmp word [packet+4],0
jne bad_frame
mov word [ext_kib],0
push ds
push es
mov ah,0x88
int 0x15
jc .no_bios
mov [cs:ext_kib],ax
.no_bios:
pop es
pop ds
in al,0xe0
mov [body+4],al
and eax,15
shl eax,20
mov [split_end],eax
movzx edx,word [ext_kib]
shl edx,10
add edx,0x100000
mov dword [extended_end],0
; BIOS includes the remapped conventional hole. Bound by the split address.
cmp edx,eax
jbe .bios_bounded
mov edx,eax
.bios_bounded:
mov [candidate_end],edx
; Only the Type 1 FEFF planar and its two 1/2 MiB connectors are decoded.
; Select planar setup briefly, preserving the original selector and flags.
pushfd
cli
in al,0x94
mov [saved_94],al
and al,0xa0
cmp al,0xa0
jne .unknown_planar
in al,0x96
test al,0x8f
jnz .unknown_planar
mov al,[saved_94]
and al,0x7f
out 0x94,al
mov dx,0x100
in al,dx
mov bl,al
inc dx
in al,dx
mov bh,al
mov dx,0x103
in al,dx
mov cl,al
mov al,[saved_94]
out 0x94,al
cmp bx,0xfeff
jne .unknown_planar
mov al,cl
and al,0xf0
cmp al,0xf0
jne .unknown_planar
xor ebx,ebx
mov al,cl
and al,3
call connector_mib
jc .unknown_planar
shr cl,2
mov al,cl
and al,3
call connector_mib
jc .unknown_planar
shl ebx,20
mov edx,[candidate_end]
cmp edx,ebx
jbe .planar_bounded
mov edx,ebx
.planar_bounded:
cmp edx,0x180002
jb .unknown_planar
mov [extended_end],edx
.unknown_planar:
popfd
.report:
mov eax,[extended_end]
mov [body],eax
in al,0xe1
mov [body+5],al
mov ax,[ext_kib]
mov [body+6],ax
mov word [reply_len],8
jmp reply
connector_mib:
; Model 80 Type 1 presence encoding: 0=1 MiB, 2=2 MiB, 3=empty.
cmp al,3
je .ok
cmp al,1
je .bad
inc ebx
test al,al
jz .ok
inc ebx
.ok: clc
ret
.bad: stc
ret
high_range:
cmp edi,0x100000
jb .bad
movzx eax,cx
add eax,edi
jc .bad
cmp eax,[extended_end]
ja .bad
clc
ret
.bad: stc
ret
high_read:
call high_range
jc bad_range
call flat_enter
jc test_bad
mov si,body
mov [reply_len],cx
.loop:
mov al,[fs:edi]
mov [si],al
inc edi
inc si
loop .loop
jmp reply
high_write:
call high_range
jc bad_range
call flat_enter
jc test_bad
mov si,packet+10
.loop:
lodsb
mov [fs:edi],al
inc edi
loop .loop
jmp reply
high_test:
mov cx,256
call high_range
jc bad_range
mov [test_address],edi
call flat_enter
jc test_bad
mov si,backup1
mov bx,backup2
mov cx,256
.save:
mov al,[fs:edi]
mov [si],al
mov ah,[fs:edi]
mov [bx],ah
cmp al,ah
jne test_bad
inc si
inc bx
inc edi
loop .save
cmp byte [nmi_seen],0
jne test_bad
mov si,backup1
mov di,backup2
push es
push ds
pop es
mov cx,256
repe cmpsb
pop es
jne test_bad
mov byte [recovery],1
mov byte [test_failed],0
mov bp,patterns
.pattern:
mov edi,[test_address]
mov al,[bp]
mov cx,256
.write:
mov [fs:edi],al
inc edi
loop .write
sub edi,256
mov cx,256
.check:
cmp al,[fs:edi]
jne .failed
inc edi
loop .check
cmp byte [nmi_seen],0
jne .failed
inc bp
cmp bp,patterns_end
jb .pattern
jmp high_restore
.failed:
mov byte [test_failed],1
high_restore:
; An explicit recovery command must reestablish flat mode first.
cmp byte [flat_active],0
jne .active
call flat_enter
jc restore_bad
.active:
mov edi,[test_address]
mov si,backup1
mov cx,256
.restore:
lodsb
mov [fs:edi],al
inc edi
loop .restore
mov edi,[test_address]
mov si,backup1
mov cx,256
.verify:
lodsb
cmp al,[fs:edi]
jne restore_bad
inc edi
loop .verify
mov byte [recovery],0
cmp byte [test_failed],0
jne test_bad
jmp reply
flat_enter:
pushad
push es
pushfd
pop dword [flat_flags]
cli
mov eax,cr0
test eax,0x80000001
jnz flat_refuse
mov [saved_cr0],eax
mov [saved_fs],fs
sgdt [saved_gdt]
sidt [saved_idt]
cmp dword [saved_idt+2],0
jne flat_refuse
cmp word [saved_idt],0x3ff
jb flat_refuse
in al,0x61
test al,0xc0
jnz flat_refuse
in al,0x92
test al,0x11            ; refuse reset/watchdog indication
jnz flat_refuse
mov [saved_92],al
or al,2
and al,0xfe
out 0x92,al
; Copy the real-mode IVT; NMI records an event without touching FS.
push ds
xor ax,ax
mov ds,ax
mov ax,0x9000
mov es,ax
xor si,si
mov di,private_ivt
mov cx,512
rep movsw
pop ds
mov word [private_ivt+8],flat_nmi
mov word [private_ivt+10],0x9000
mov byte [nmi_seen],0
lidt [protected_idtr]
lgdt [flat_gdtr]
mov eax,[saved_cr0]
or eax,1
mov cr0,eax
jmp 8:pm_enter
pm_enter:
mov ax,16
mov fs,ax
mov eax,[saved_cr0]
mov cr0,eax
jmp 0x9000:rm_enter
rm_enter:
lidt [private_idtr]
mov byte [flat_active],1
; Verify A20 with reversible writes in two reserved words, preserving both.
mov ax,[fs:dword 0x80000]
mov bx,[fs:dword 0x180000]
mov word [fs:dword 0x80000],0x55aa
mov word [fs:dword 0x180000],0xaa55
cmp word [fs:dword 0x80000],0x55aa
pushf
mov [fs:dword 0x180000],bx
mov [fs:dword 0x80000],ax
popf
jne .a20_failed
pop es
popad
clc
ret
.a20_failed:
call flat_leave
pop es
popad
stc
ret
flat_refuse:
push dword [flat_flags]
popfd
pop es
popad
stc
ret
flat_leave:
cmp byte [flat_active],0
je flat_done
pushad
cli
; Restore FS's real-mode base/limit explicitly via a 64 KiB descriptor.
movzx eax,word [saved_fs]
shl eax,4
mov [restore_descriptor+2],ax
shr eax,16
mov [restore_descriptor+4],al
lidt [protected_idtr]
mov eax,[saved_cr0]
or eax,1
mov cr0,eax
jmp 8:pm_leave
pm_leave:
mov ax,24
mov fs,ax
mov eax,[saved_cr0]
mov cr0,eax
jmp 0x9000:rm_leave
rm_leave:
mov fs,[saved_fs]
lidt [saved_idt]
lgdt [saved_gdt]
in al,0x92
and al,0xfc
mov ah,[saved_92]
and ah,2
or al,ah
out 0x92,al
mov byte [flat_active],0
cmp byte [nmi_seen],0
je .no_nmi
in al,0x90
.no_nmi:
popad
push dword [flat_flags]
popfd
flat_done: ret
flat_nmi:
mov byte [cs:nmi_seen],1
iret
; PM fault during transition: restore real mode and stop in resident monitor.
; No target-memory test has begun on the entry path. Never return to BASIC.
pm_fault:
mov eax,[cs:saved_cr0]
mov cr0,eax
jmp 0x9000:transition_failed
transition_failed:
mov ax,0x9000
mov ds,ax
mov ss,ax
mov sp,0xbff0
mov byte [flat_active],1
call flat_leave
mov byte [recovery],2
mov byte [status],6
mov word [reply_len],0
jmp reply
align 8
flat_gdt:
dq 0
dw 0xffff,0x0000
db 0x09,0x9a,0x00,0x00 ; 16-bit code base 90000
dw 0xffff,0x0000
db 0x00,0x92,0x8f,0x00 ; 4 GiB data, 16-bit default
restore_descriptor:
dw 0xffff,0
db 0,0x92,0,0
flat_gdtr: dw 31
dd 0x90000+flat_gdt
protected_idtr: dw 32*8-1
dd 0x90000+protected_idt
protected_idt:
%rep 32
dw pm_fault,8
db 0,0x86
dw 0
%endrep
private_idtr: dw 0x3ff
dd 0x90000+private_ivt
saved_gdt: times 6 db 0
saved_idt: times 6 db 0
saved_cr0: dd 0
flat_flags: dd 0
saved_fs: dw 0
saved_92: db 0
flat_active: db 0
nmi_seen: db 0
ext_kib: dw 0
extended_end: dd 0
split_end: dd 0
private_ivt: times 1024 db 0

candidate_end: dd 0
saved_94: db 0
