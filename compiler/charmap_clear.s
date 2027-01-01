# compiler/charmap_clear.s | Ordinary AMD64 witness, no TUI implementation.
# Link only with the object defining clear_grid. See charmap_link.md.
# Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
.role program
.bss
target:
 .zero 32
seen:
 .zero 8

.text
.extern clear_grid
.globl program_main
program_main:
 pushq %rbx
 movq %rsp, %rbx
 leaq target(%rip), %rdi
 call clear_grid
 movq %rax, %rcx
 movq $6, %rax
 cmpq %rsp, %rbx
 jne .Ldone
 movq $5, %rax
 cmpq $73, %rcx
 jne .Ldone
 leaq seen(%rip), %rcx
 movq (%rcx), %rax
 testq %rax, %rax
 jne .Ldone
 movq $1, %rax
.Ldone:
 popq %rbx
 retq

.globl tui_clear
tui_clear:
 # Record exactly one call. Never dereference the incoming pointer.
 leaq seen(%rip), %rcx
 movq (%rcx), %rax
 movq $7, %rdx
 testq %rax, %rax
 jne .Lrecord
 movq $2, %rdx
 leaq target(%rip), %rax
 cmpq %rax, %rdi
 jne .Lrecord
 # One eightbyte, paper (0xabcdef) above ink (0x123456).
 movq $3, %rdx
 movq $11259375, %rax
 shlq $32, %rax
 addq $1193046, %rax
 cmpq %rax, %rsi
 jne .Lrecord
 movq $4, %rdx
 movq $15, %rax
 andq %rsp, %rax
 cmpq $8, %rax
 jne .Lrecord
 movq $73, %rdx
.Lrecord:
 movq %rdx, (%rcx)
 # The caller owes its own 73. A void call supplies no result.
 movq $-1, %rdi
 movq $-2, %rsi
 movq $-3, %rdx
 movq $-4, %rcx
 movq $-5, %r8
 movq $-9, %rax
 retq
