# compiler/charmap_clear_host.s | Linux AMD64 checks beyond Stage 0 AS.
# Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
.section .rodata
.p2align 3
.Lbp:  .quad 0x8123456789abcdef
.L13:  .quad 0x923456789abcdef0
.L14:  .quad 0xa3456789abcdef01
.L15:  .quad 0xb456789abcdef012

.text
.globl main
main:
 # Every run must exercise the upper half of the actual target pointer.
 leaq clear_target(%rip), %rax
 shrq $32, %rax
 jne .Lhigh
 movl $9, %eax
 retq
.Lhigh:
 pushq %rbp
 pushq %r12
 pushq %r13
 pushq %r14
 pushq %r15
 movq .Lbp(%rip), %rbp
 movq %rsp, %r12
 movq .L13(%rip), %r13
 movq .L14(%rip), %r14
 movq .L15(%rip), %r15
 call program_main
 cmpq .Lbp(%rip), %rbp
 jne .Lbad
 cmpq %rsp, %r12
 jne .Lbad
 cmpq .L13(%rip), %r13
 jne .Lbad
 cmpq .L14(%rip), %r14
 jne .Lbad
 cmpq .L15(%rip), %r15
 je .Ldone
.Lbad:
 movl $8, %eax
.Ldone:
 popq %r15
 popq %r14
 popq %r13
 popq %r12
 popq %rbp
 retq

# Tail jump preserves the observed entry stack and both argument registers.
.globl __wrap_tui_clear
__wrap_tui_clear:
 movq $-6, %r9
 movq $-7, %r10
 movq $-8, %r11
 jmp __real_tui_clear
.section .note.GNU-stack,"",@progbits
