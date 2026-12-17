.intel_syntax noprefix
.section .text
.globl hook_entry
hook_entry:
    test rcx, rcx
    jz .Lorig
    movzx eax, word ptr [rcx]
    or eax, 0x20
    cmp eax, 'f'
    jne .Lorig
    lea r10, [rip + fw_name]
    xor edx, edx
.Lloop:
    movzx eax, word ptr [rcx + rdx*2]
    movzx r11d, word ptr [r10 + rdx*2]
    or eax, 0x20
    cmp eax, r11d
    jne .Lorig
    inc edx
    cmp edx, 15
    jne .Lloop
    cmp word ptr [rcx + rdx*2], 0
    jne .Lorig
    /* RAGE (0xd4b04) только проверяет GetModuleHandleW(L"firewallapi.dll") != 0
     * и сразу теряет handle (test rax,rax в 0xd4b0a). Возвращаем валидный
     * HMODULE уже загруженного процесса (PEB->ImageBaseAddress), не вызывая
     * LdrLoadDll/LoadLibraryExW: Wine-загрузчик падает на 0x57dcd. */
    mov rax, qword ptr gs:[0x60]
    mov rax, qword ptr [rax + 0x10]
    test rax, rax
    jnz .Ldone
    mov eax, 1
.Ldone:
    ret
.Lorig:
    jmp gmhw_resume
.balign 8
fw_name:
    .short 'f','i','r','e','w','a','l','l','a','p','i','.','d','l','l',0
