; Monitor builds use the same diagnostic algorithm with framed UART output.
; All other OUT instructions retain their original semantics.
%define P2_MONITOR 1
%define ENTRY_SEG 0x7000
%imacro out 2
%ifidni %1,dx
%ifidni %2,al
    pushf
    cmp dx,0x3f8
    jne %%hardware
    call 0x9000:3
    jmp %%done
%%hardware:
    out dx,al
%%done:
    popf
%else
    out %1,%2
%endif
%else
    out %1,%2
%endif
%endmacro
