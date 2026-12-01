; PC004 real-mode 387 smoke test; preserve 94-byte NPX state and IRQ0 vector.
; IRQ0 remains chained to BIOS; two-second watchdog redirects stalled execution.
; No CR0/PIC/PIT writes. All numeric exceptions masked during calculations.
bits 16
%ifndef CLOCK_LOOPS
%define CLOCK_LOOPS 32768
%endif
%ifndef CLOCK_WAIT
%define CLOCK_WAIT 1000000
%endif
pushf
pushad
push ds
push es
push cs
pop ds
cld
call base
base:
pop bx
sub bx,base
mov eax,cr0
test al,0x0d                  ; refuse PE, EM or TS
jnz rejected
test al,0x10                  ; 387 interface selected
jz rejected
fnstsw ax
test ax,0x80                  ; do not disturb pending unmasked exceptions
jnz rejected
xor ax,ax
mov es,ax
in al,0x21
test al,1                     ; IRQ0 must already be enabled
jnz rejected
cli
mov eax,[es:0x20]
mov [bx+old8],eax
lea ax,[bx+timer]
mov [es:0x20],ax
mov [es:0x22],cs
sti
protected_start:
fnsave [bx+original]
fnstsw ax                     ; synchronized completion of previous ESC
mov byte [bx+saved],1
fnstcw [bx+init_cw]
mov [bx+init_sw],ax
%ifdef CLOCK_TEST
mov ax,0x40
mov es,ax
lea di,[bx+clock_samples]
lea si,[bx+results]
mov bp,3
clock_round:
%macro measure_sqrt 1
mov byte [bx+ticks],240
%1
fnstsw ax
mov edx,[es:0x6c]
mov ecx,CLOCK_WAIT
%%align:
mov eax,[es:0x6c]
cmp eax,edx
jne %%start
dec ecx
jnz %%align
mov byte [bx+outcome],4
jmp restore
%%start:
mov [di],eax
mov cx,CLOCK_LOOPS
%%body:
times 48 fsqrt
loop %%body
fnstsw ax
mov eax,[es:0x6c]
mov [di+4],eax
fstp qword [si]
add di,8
add si,8
%endmacro
measure_sqrt fldz
measure_sqrt fld1
dec bp
jnz clock_round
%else
%macro calc 2
fild word [bx+seven]
%1 word [bx+three]
fstp qword [bx+results+%2]
%endmacro
calc fiadd,0
calc fisub,8
calc fimul,16
fild word [bx+twentyone]
fidiv word [bx+three]
fstp qword [bx+results+24]
fild word [bx+two]
fsqrt
fstp qword [bx+results+32]
fldpi
fidiv word [bx+six]
fsin
fstp qword [bx+results+40]
xor si,si
mov cx,8
load_stack:
fild word [bx+stack_values+si]
add si,2
loop load_stack
xor si,si
mov cx,8
unload_stack:
fistp dword [bx+stack_results+si]
add si,4
loop unload_stack
xor si,si
xor di,di
mov cx,4
rounding:
fldcw [bx+round_modes+si]
fld dword [bx+two_half]
fistp dword [bx+round_results+di]
add si,2
add di,4
loop rounding
xor si,si
xor di,di
mov cx,3
precision:
fldcw [bx+precision_modes+si]
fnstcw [bx+precision_controls+si]
fld1
fadd dword [bx+epsilon24]
fsub dword [bx+one]
fstp qword [bx+precision_results+di]
fld1
fadd qword [bx+epsilon53]
fsub dword [bx+one]
fstp qword [bx+precision_results+di+8]
add si,2
add di,16
loop precision
%endif
fnstsw ax
mov [bx+final_sw],ax
mov byte [bx+completed],1
jmp restore
recover:
mov byte [bx+outcome],2
fninit                        ; abort a pending numeric operation without WAIT
cmp byte [bx+saved],1
jne cleanup
restore:
mov byte [bx+restoring],1
mov byte [bx+ticks],36
frstor [bx+original]
fnsave [bx+verified]
fnstsw ax
frstor [bx+original]
fnstsw ax
mov byte [bx+restored],1
jmp cleanup
restore_timeout:
mov byte [bx+outcome],3
fninit
protected_end:
cleanup:
cli
xor ax,ax
mov es,ax
mov eax,[bx+old8]
mov [es:0x20],eax
jmp send
rejected:
mov byte [bx+outcome],1
send:
; Restore caller IF before serial output; final POPF restores all original flags.
mov bp,sp
test word [ss:bp+36],0x200
jz send_start
sti
send_start:
lea si,[bx+packet]
mov bp,packet_end-packet
next:
lodsb
mov ah,al
mov dx,0x3fd
xor cx,cx
wait_tx:
in al,dx
test al,0x20
jnz ready
loop wait_tx
jmp done
ready:
mov al,ah
mov dx,0x3f8
out dx,al
dec bp
jnz next
done:
pop es
pop ds
popad
popf
retf

timer:
push bp
mov bp,sp
pushad
push ds
push cs
pop ds
call timer_base
timer_base:
pop bx
sub bx,timer_base
push ds
push bx
pushf
call far [bx+old8]             ; BIOS advances clock and acknowledges IRQ0
pop bx
pop ds
mov ax,cs
cmp [ss:bp+4],ax
jne timer_done
mov ax,[ss:bp+2]
sub ax,bx
cmp ax,protected_start
jb timer_done
cmp ax,protected_end
jae timer_done
dec byte [bx+ticks]
jnz timer_done
lea ax,[bx+recover]
cmp byte [bx+restoring],0
je redirect
lea ax,[bx+restore_timeout]
redirect:
mov [ss:bp+2],ax
; Restart frame already preserves the interrupted registers, including BX base.
timer_done:
pop ds
popad
pop bp
iret

old8: dd 0
ticks: db 36
saved: db 0
restoring: db 0
%ifndef CLOCK_TEST
seven: dw 7
three: dw 3
twentyone: dw 21
two: dw 2
six: dw 6
stack_values: dw 11,22,33,44,55,66,77,88
round_modes: dw 0x037f,0x077f,0x0b7f,0x0f7f
two_half: dd 2.5
precision_modes: dw 0x007f,0x027f,0x037f
epsilon24: dd 0x33800000
epsilon53: dq 0x3ca0000000000000
one: dd 1.0
%endif
packet:
%ifdef CLOCK_TEST
db 'FPC1'
%else
db 'FPU1'
%endif
outcome: db 0
completed: db 0
restored: db 0
reserved: db 0
init_cw: dw 0xffff
init_sw: dw 0xffff
final_sw: dw 0xffff
results: times 6 dq 0
%ifndef CLOCK_TEST
stack_results: times 8 dd 0
round_results: times 4 dd 0
%endif
original: times 94 db 0xa5
verified: times 94 db 0x5a
%ifndef CLOCK_TEST
precision_controls: times 3 dw 0
precision_results: times 6 dq 0
%endif
%ifdef CLOCK_TEST
dw CLOCK_LOOPS,48
clock_samples: times 6 dd 0,0
%endif
packet_end:
%ifndef P2_MONITOR
times 1024-($-$$) db 0
%endif
