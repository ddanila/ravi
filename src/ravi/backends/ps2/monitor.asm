; P2 v1, 386 real mode. Resident physical 90000..9BFFF.
; CALL: 7000:0000, private 7000:FFFC stack; RETF required.
; Output service FAR CALL 9000:0003, AL byte; preserves registers/flags.
bits 16
org 0
jmp strict word entry
jmp strict word emit_service
entry:
pushfd
pushad
push ds
push es
push fs
push gs
mov [cs:old_ss],ss
mov [cs:old_sp],sp
cli
mov ax,cs
mov ss,ax
mov sp,0xbff0
mov ds,ax
mov es,ax
cld
sti
mov word [last_id],0
mov word [sealed],0
mov byte [recovery],0
command:
mov ax,cs
mov ds,ax
mov es,ax
cld
; A truncated frame times out and returns to a sync search. No command acts
; before its complete bounded body and CRC have been received.
call rx
jc command
cmp al,0xa5
jne command
call rx
jc command
cmp al,0x5a
jne command
mov di,packet
mov cx,6
call receive
jc command
cmp byte [packet],1
jne command
mov cx,[packet+4]
cmp cx,256
ja command
add cx,2
call receive
jc command
mov si,packet
mov cx,[packet+4]
add cx,6
call crc
cmp bx,[si]
jne command
mov ax,[packet+2]
cmp ax,[last_id]
jbe command                 ; never repeat a completed/uncertain CALL
mov [last_id],ax
mov byte [status],0
mov word [reply_len],0
cmp byte [recovery],0
je dispatch
cmp byte [packet+1],9
je recover
cmp byte [packet+1],1
jne restore_bad
dispatch:
mov al,[packet+1]
cmp al,1
je identify
cmp al,2
je read_memory
cmp al,3
je write_memory
cmp al,4
je seal
cmp al,5
je invoke
cmp al,6
je leave
cmp al,7
je map
cmp al,8
je test_memory
cmp al,10
je extended_info
mov byte [status],4
jmp reply
bad_range:
mov byte [status],2
jmp reply
bad_frame:
mov byte [status],1
jmp reply
identify:
cmp word [packet+4],0
jne bad_frame
mov si,identity
mov di,body
mov cx,identity_end-identity
rep movsb
mov word [reply_len],identity_end-identity
jmp reply
map:
cmp word [packet+4],0
jne bad_frame
xor ax,ax
mov es,ax
mov ax,[es:0x413]
mov [body],ax
mov ax,[es:0x40e]
mov [body+2],ax
mov ax,[old_ss]
mov [body+4],ax
mov ax,[old_sp]
mov [body+6],ax
mov word [reply_len],8
jmp reply
; EDI linear address, CX length. v1 conventional read allows RAM + ROM,
; excludes VGA/device aperture A0000..EFFFF and address wrap.
read_memory:
cmp word [packet+4],6
jne bad_frame
mov edi,[packet+6]
mov cx,[packet+10]
cmp cx,256
ja bad_range
test cx,cx
jz bad_range
movzx eax,cx
add eax,edi
jc bad_range
cmp edi,0x100000
jae high_read
cmp eax,0x100000
ja bad_range
cmp edi,0xf0000
jae .allowed
cmp eax,0xa0000
ja bad_range
.allowed:
call address_es
mov si,body
mov [reply_len],cx
.copy:
mov al,[es:di]
mov [si],al
inc si
inc di
loop .copy
jmp reply
write_memory:
mov cx,[packet+4]
cmp cx,4
jbe bad_frame
sub cx,4
mov edi,[packet+6]
cmp edi,0x100000
jae high_write
call writable
jc bad_range
mov word [sealed],0
call address_es
mov si,packet+10
rep movsb
jmp reply
; Protected reservations: ordinary writes only 20000..5FFFF, 70000..7EFFF,
; 80000..8FFFF. The 60000 relocation workspace is diagnostic-owned.
writable:
movzx eax,cx
add eax,edi
jc .bad
cmp edi,0x20000
jb .bad
cmp eax,0x60000
jbe .ok
cmp edi,0x70000
jb .bad
cmp eax,0x7f000
jbe .ok
cmp edi,0x80000
jb .bad
cmp eax,0x90000
ja .bad
.ok: clc
ret
.bad: stc
ret
address_es:
mov eax,edi
shr eax,4
mov es,ax
and di,15
ret
seal:
cmp word [packet+4],4
jne bad_frame
mov cx,[packet+6]
test cx,cx
jz bad_range
cmp cx,61440
ja bad_range
push ds
mov ax,0x7000
mov ds,ax
xor si,si
call crc
pop ds
cmp bx,[packet+8]
jne bad_frame
mov ax,[packet+6]
mov [sealed],ax
mov [sealed_crc],bx
jmp reply
invoke:
cmp word [packet+4],0
jne bad_frame
cmp word [sealed],0
je unsealed
; Check the image again immediately before execution.
push ds
mov cx,[sealed]
mov ax,0x7000
mov ds,ax
xor si,si
call crc
pop ds
cmp bx,[sealed_crc]
jne unsealed
; Seal CRC is stored separately so arbitrary commands cannot overwrite it.
; upload readback + seal establish validity; write commands invalidate it.
mov word [output_count],0
mov [monitor_sp],sp
pushfd
pop dword [call_flags]
cli
mov ax,0x7000
mov ss,ax
mov sp,0xfffc
mov ds,ax
mov es,ax
xor ax,ax
mov fs,ax
mov gs,ax
cld
sti
call 0x7000:0
cli
mov ax,0x9000
mov ss,ax
mov sp,[cs:monitor_sp]
mov ds,ax
mov es,ax
push dword [call_flags]
popfd
cld
call flush_output
mov byte [status],0
mov word [reply_len],0
jmp reply
unsealed:
mov byte [status],3
jmp reply
leave:
cmp word [packet+4],0
jne bad_frame
call send_reply
cli
mov ss,[old_ss]
mov sp,[old_sp]
pop gs
pop fs
pop es
pop ds
popad
popfd
retf
; Preserving 256-byte pattern test. Both backups stay resident after failure.
test_memory:
cmp word [packet+4],4
jne bad_frame
mov edi,[packet+6]
test edi,255
jnz bad_range
mov cx,256
cmp edi,0x100000
jae high_test
call writable
jc bad_range
mov [test_address],edi
call address_es
mov si,backup1
mov bx,backup2
mov cx,256
.save:
mov al,[es:di]
mov [si],al
mov ah,[es:di]
mov [bx],ah
cmp al,ah
jne test_bad
inc si
inc bx
inc di
loop .save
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
call address_es
mov al,[bp]
mov cx,256
rep stosb
sub di,256
mov cx,256
.check:
cmp al,[es:di]
jne .failed
inc di
loop .check
inc bp
cmp bp,patterns_end
jb .pattern
jmp restore
.failed:
mov byte [test_failed],1
restore:
cmp dword [test_address],0x100000
jae high_restore
mov edi,[test_address]
call address_es
mov si,backup1
mov cx,256
rep movsb
mov edi,[test_address]
call address_es
mov si,backup1
mov cx,256
repe cmpsb
jne restore_bad
mov byte [recovery],0
cmp byte [test_failed],0
jne test_bad
jmp reply
test_bad:
mov byte [status],5
jmp reply
restore_bad:
mov byte [status],6
jmp reply
recover:
cmp byte [recovery],1
jne restore_bad
cmp word [packet+4],1
jne bad_frame
cmp byte [packet+6],1
je restore
cmp byte [packet+6],2
jne bad_frame
mov si,backup2
mov di,backup1
mov cx,256
rep movsb
jmp restore
reply:
call flat_leave
call send_reply
jmp command
send_reply:
push es
push ds
pop es
mov byte [response],1
mov al,[status]
mov [response+1],al
mov ax,[last_id]
mov [response+2],ax
mov ax,[reply_len]
mov [response+4],ax
mov si,response
mov cx,ax
add cx,6
call crc
mov [si],bx
mov al,0xa5
call tx
mov al,0x5a
call tx
mov si,response
mov cx,[reply_len]
add cx,8
.loop:
lodsb
call tx
jc .done
loop .loop
.done:
pop es
ret
; Payload service. Keep caller registers, segments, flags and stack intact.
emit_service:
pushfd
pushad
push ds
push es
mov bx,0x9000
mov ds,bx
mov bx,[output_count]
mov [body+bx],al
inc bx
mov [output_count],bx
cmp bx,256
jb .done
call flush_output
.done:
pop es
pop ds
popad
popfd
retf
flush_output:
mov ax,[output_count]
test ax,ax
jz .done
mov [reply_len],ax
mov byte [status],0x80
call send_reply
mov word [output_count],0
.done: ret
receive:
.loop:
call rx
jc .done
stosb
loop .loop
.done: ret
rx:
push ecx
push dx
mov ecx,4000000
mov dx,0x3fd
.wait:
in al,dx
test al,1
jnz .ready
a32 loop .wait
stc
jmp .done
.ready:
mov dx,0x3f8
in al,dx
clc
.done:
pop dx
pop ecx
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
stc
jmp .done
.ready:
mov al,ah
mov dx,0x3f8
out dx,al
clc
.done:
pop dx
pop cx
pop ax
ret
crc:
mov bx,0xffff
.byte:
lodsb
xor bh,al
mov dl,8
.bit:
shl bx,1
jnc .next
xor bx,0x1021
.next:
dec dl
jnz .bit
loop .byte
ret
identity: db 'P2',1,0,'real-mode',0
identity_end:
patterns: db 0,255,170,85,1,2,4,8,16,32,64,128
patterns_end:
old_ss: dw 0
old_sp: dw 0
monitor_sp: dw 0
call_flags: dd 0
last_id: dw 0
sealed: dw 0
sealed_crc: dw 0
status: db 0
recovery: db 0
test_failed: db 0
reply_len: dw 0
output_count: dw 0
test_address: dd 0
packet: times 264 db 0
response: times 6 db 0
body: times 258 db 0
backup1: times 256 db 0
backup2: times 256 db 0
%include "unreal.inc"
%if $-$$ > 32768
%error Monitor image too large
%endif
