# compiler/reference.S | Independent Q35 entry and integer ABI witness.
# Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
# external.py supplies HAS_ARG, ARGUMENT and RETURN_BITS for one case.
.text
.globl start
start:
    movq $101, %rbx
    movq $102, %rbp
    movq %rsp, %r12
    movq $104, %r13
    movq $105, %r14
    movq $106, %r15
    call program_main
    cmpq $101, %rbx
    jne failed
    cmpq $102, %rbp
    jne failed
    cmpq %rsp, %r12
    jne failed
    cmpq $104, %r13
    jne failed
    cmpq $105, %r14
    jne failed
    cmpq $106, %r15
    jne failed
    pushfq
    popq %r11
    testq $1024, %r11
    jne failed
    int $0x80
    ud2
failed:
    movq $-1, %rax
    int $0x80
    ud2

.globl reference
reference:
    pushq %rbp
    movq %rsp, %rbp
    subq $0, %rsp
    movq %rsp, %r10
    testq $15, %r10
    jne failed
    # Measure the deepest point from the entry stack top. Two return
    # addresses, two saved frame pointers and one 16-byte caller frame.
    movq %r12, %r11
    subq %r10, %r11
    cmpq $48, %r11
    jne failed
.if HAS_ARG
    # Require the compiler's full canonical RDI, even for narrow inputs.
    movabsq $ARGUMENT, %r10
    cmpq %r10, %rdi
    jne failed
.endif
    # Destroy volatile temporaries. Unused high result bits are arbitrary.
    movq $-1, %rdi
    movq $-2, %rsi
    movq $-3, %rdx
    movq $-4, %rcx
    movq $-5, %r8
    movq $-6, %r9
    movq $-7, %r10
    movq $-8, %r11
    movabsq $RETURN_BITS, %rax
    leave
    retq
