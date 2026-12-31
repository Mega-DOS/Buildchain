# Ordinary caller for the stream ABI check. See filter.md.
# Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
.role program
.text
.globl stream_main
.extern have_input
.extern have_output
.extern read_byte
.extern write_byte
stream_main:
 pushq %rbx
 subq $16, %rsp
 movq %rsp, %rbx
 movq $0, %rax
 movq %rax, (%rsp)
 movq %rax, 8(%rsp)
 call have_input
 cmpq %rsp, %rbx
 jne .Lwrong
 testq %rax, %rax
 je .Lmissing_input
 call have_output
 cmpq %rsp, %rbx
 jne .Lwrong
 testq %rax, %rax
 je .Lmissing_output
 movq $256, %rdi
 call write_byte
 cmpq %rsp, %rbx
 jne .Lwrong
 cmpq $1, %rax
 jne .Lwrong
.Lcopy:
 call read_byte
 cmpq %rsp, %rbx
 jne .Lwrong
 cmpq $-1, %rax
 je .Lsuccess
 cmpq $255, %rax
 ja .Lwrong
 movq %rax, %rdi
 call write_byte
 cmpq %rsp, %rbx
 jne .Lwrong
 testq %rax, %rax
 je .Lcopy
 cmpq $2, %rax
 jne .Lwrong
 jmp .Lreturn
.Lmissing_input:
 call read_byte
 cmpq %rsp, %rbx
 jne .Lwrong
 cmpq $-2, %rax
 jne .Lwrong
 movq $1, %rax
 jmp .Lreturn
.Lmissing_output:
 movq $42, %rdi
 call write_byte
 cmpq %rsp, %rbx
 jne .Lwrong
 cmpq $1, %rax
 jne .Lwrong
 jmp .Lreturn
.Lsuccess:
 movq $0, %rax
.Lreturn:
 movq (%rsp), %rcx
 testq %rcx, %rcx
 jne .Lwrong
 movq 8(%rsp), %rcx
 testq %rcx, %rcx
 je .Lexit
.Lwrong:
 movq $3, %rax
.Lexit:
 addq $16, %rsp
 popq %rbx
 retq
