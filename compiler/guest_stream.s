# Standalone raw-stream entry for the production Mega-DOS compiler seed.
# Launch validation and transfers follow experiments/ccstream/cc.c.
# Publish validated handles only during this program's stream_main.
# Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
.role program
.stack 262144
.text
.extern stream_main
.globl have_input
.globl have_output
.globl have_log
.globl read_byte
.globl write_byte
.globl write_log_byte
.globl program_main
program_main:
 subq $40, %rsp
 movq $0, %rax
 movq %rax, (%rsp)
 movq %rax, 8(%rsp)
 movq %rax, 16(%rsp)
 cmpq $48, %rsi
 jb .Lbad
 movl (%rdi), %eax
 cmpq $1347175501, %rax
 jne .Lbad
 movl 4(%rdi), %eax
 cmpq $3145729, %rax
 jne .Lbad
 movl 8(%rdi), %eax
 cmpq %rsi, %rax
 jne .Lbad
 movl 12(%rdi), %eax
 testq %rax, %rax
 jne .Lbad
 movl 36(%rdi), %eax
 testq %rax, %rax
 jne .Lbad
 movl 40(%rdi), %eax
 testq %rax, %rax
 jne .Lbad
 movl 44(%rdi), %eax
 testq %rax, %rax
 jne .Lbad
 movl 32(%rdi), %ecx
 cmpq $3, %rcx
 ja .Lbad
 movq $16, %rax
 imulq %rcx, %rax
 addq $48, %rax
 cmpq %rsi, %rax
 jne .Lbad
 addq $48, %rdi
.Lgrant:
 testq %rcx, %rcx
 je .Lstart
 movl 4(%rdi), %eax
 testq %rax, %rax
 je .Lbad
 movq %rax, %rdx
 movq (%rsp), %rax
 cmpq %rdx, %rax
 je .Lbad
 movq 8(%rsp), %rax
 cmpq %rdx, %rax
 je .Lbad
 movq 16(%rsp), %rax
 cmpq %rdx, %rax
 je .Lbad
 movl (%rdi), %eax
 cmpq $1, %rax
 je .Lrole1
 cmpq $2, %rax
 je .Lrole2
 cmpq $3, %rax
 je .Lrole3
 jmp .Lbad
.Lrole1:
 movl 8(%rdi), %eax
 cmpq $1, %rax
 jne .Lbad
 movl 12(%rdi), %eax
 cmpq $65792, %rax
 jne .Lbad
 movq 0(%rsp), %rax
 testq %rax, %rax
 jne .Lbad
 movq %rdx, 0(%rsp)
 jmp .Lnext
.Lrole2:
 movl 8(%rdi), %eax
 cmpq $2, %rax
 jne .Lbad
 movl 12(%rdi), %eax
 cmpq $524544, %rax
 jne .Lbad
 movq 8(%rsp), %rax
 testq %rax, %rax
 jne .Lbad
 movq %rdx, 8(%rsp)
 jmp .Lnext
.Lrole3:
 movl 8(%rdi), %eax
 cmpq $2, %rax
 jne .Lbad
 movl 12(%rdi), %eax
 cmpq $524544, %rax
 jne .Lbad
 movq 16(%rsp), %rax
 testq %rax, %rax
 jne .Lbad
 movq %rdx, 16(%rsp)
 jmp .Lnext
.Lnext:
 addq $16, %rdi
 subq $1, %rcx
 jmp .Lgrant
.Lstart:
 leaq .Linput_slot(%rip), %rcx
 movq (%rsp), %rax
 movq %rax, (%rcx)
 leaq .Loutput_slot(%rip), %rcx
 movq 8(%rsp), %rax
 movq %rax, (%rcx)
 leaq .Llog_slot(%rip), %rcx
 movq 16(%rsp), %rax
 movq %rax, (%rcx)
 call stream_main
 jmp .Ldone
.Lbad:
 movq $1, %rax
.Ldone:
 movq $0, %rdx
 leaq .Linput_slot(%rip), %rcx
 movq %rdx, (%rcx)
 leaq .Loutput_slot(%rip), %rcx
 movq %rdx, (%rcx)
 leaq .Llog_slot(%rip), %rcx
 movq %rdx, (%rcx)
 addq $40, %rsp
 retq
have_input:
 leaq .Linput_slot(%rip), %rax
 movq (%rax), %rax
 retq
have_output:
 leaq .Loutput_slot(%rip), %rax
 movq (%rax), %rax
 retq
have_log:
 leaq .Llog_slot(%rip), %rax
 movq (%rax), %rax
 retq
read_byte:
 leaq .Linput_slot(%rip), %rcx
 movq (%rcx), %rcx
 testq %rcx, %rcx
 je .Lread_error
 movq $3, %rax
 movq $0, %rdx
 movq $1, %r8
 int $129
 movq %r8, %rcx
 cmpq $3, %rax
 je .Leof
 testq %rax, %rax
 jne .Lread_error
 cmpq $1, %rcx
 jne .Lread_error
 cmpq $255, %rdx
 ja .Lread_error
 movq %rdx, %rax
 retq
.Leof:
 testq %rcx, %rcx
 jne .Lread_error
 movq $-1, %rax
 retq
.Lread_error:
 movq $-2, %rax
 retq
write_byte:
 leaq .Loutput_slot(%rip), %rcx
 movq (%rcx), %rcx
 jmp .Lwrite
write_log_byte:
.Ldiagnose:
 leaq .Llog_slot(%rip), %rcx
 movq (%rcx), %rcx
.Lwrite:
 testq %rcx, %rcx
 je .Lwrite_error
 cmpq $255, %rdi
 ja .Lwrite_error
 movq $2, %rax
 movq %rdi, %rdx
 movq $1, %r8
 int $129
 movq %r8, %rcx
 cmpq $2, %rax
 je .Lfull
 testq %rax, %rax
 jne .Lwrite_error
 cmpq $1, %rcx
 jne .Lwrite_error
 retq
.Lfull:
 testq %rcx, %rcx
 jne .Lwrite_error
 retq
.Lwrite_error:
 movq $1, %rax
 retq
.bss
.Linput_slot:
.zero 8
.Loutput_slot:
.zero 8
.Llog_slot:
.zero 8
