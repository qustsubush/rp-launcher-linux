.intel_syntax noprefix
.section .payload,"ax",@progbits
.globl ntdll_hook_entry
ntdll_hook_entry:
    pushfq
    push rax
    push rcx
    push rdx
    push rbx
    push rbp
    push rsi
    push rdi
    push r8
    push r9
    push r10
    push r11
    push r12
    push r13
    push r14
    push r15
    mov rdi, qword ptr [rsp + 64]
    mov rsi, qword ptr [rsp + 72]
    mov rdx, qword ptr [rsp + 96]
    sub rsp, 8
    call log_segv
    add rsp, 8
    test eax, eax
    jne .Lredirect
    pop r15
    pop r14
    pop r13
    pop r12
    pop r11
    pop r10
    pop r9
    pop r8
    pop rdi
    pop rsi
    pop rbp
    pop rbx
    pop rdx
    pop rcx
    pop rax
    popfq
    push rbp
    xor eax, eax
    mov ecx, 0x13
    jmp segv_handler_resume
.Lredirect:
    /* ucontext уже поправлен: возвращаемся в restorer ядра (ret), не заходя
     * в штатный segv_handler Wine. */
    pop r15
    pop r14
    pop r13
    pop r12
    pop r11
    pop r10
    pop r9
    pop r8
    pop rdi
    pop rsi
    pop rbp
    pop rbx
    pop rdx
    pop rcx
    pop rax
    popfq
    ret
