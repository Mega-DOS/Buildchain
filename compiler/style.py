"""Void calls with a pair of unsigned words. See README.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
from hashlib import sha256

import headers as h
from parameters import INCLUDE

WRAPPER = INCLUDE + (
    b"long clear_grid(struct tui_screen *s) { "
    b"tui_clear(s, (struct tui_style){0x123456, 0xabcdef}); return 73; }\n")


def prefix(main):
    """Keep the original client's first clear and supply a test return."""
    return main[:main.index(b"    int x =")] + b"    return 73;\n}\n"


def check_caller(source, log, obj):
    # Pin both AS products to the callers exercised against the real
    # providers. The guest wrapper also executes against the witness below.
    if source == WRAPPER:
        origin, digest = 70, "f3c6cc17f99aa7f1d89cca222f52e71a67eec03adf1f684d2268acf87b2af45e"
    else:
        origin, digest = 428, "4bf5087f3397fe6e5ad00cbfdaca3e8ac4f0cfaaa65305e06da78800bae7e91c"
    call = b"external tui_clear byte=%d argument=record *,record result=void\r\n" % origin
    if source.index(b"tui_clear(") != origin or log.count(call) != 1:
        raise ValueError("Wrong clear signature or location")
    if sha256(obj).hexdigest() != digest:
        raise ValueError("Recheck clear arguments, call and return in COFF")


def refusals(entries):
    for name, old, new, mark, reason in (
            ("result", b"tui_clear", b"return tui_clear", b"tui_clear", b"unsupported void call"),
            ("pointer", b"screen *s", b"cell *s", b"s, (", b"incompatible pointer"),
            ("address", b"(struct tui_style){0x123456, 0xabcdef}", b"s", b"s);", b"unexpected token"),
            ("short", b", 0xabcdef", b"", b"}", b"unexpected token"),
            ("extra", b"0xabcdef", b"0xabcdef,7", b"7}", b"unexpected token"),
            ("digits", b"0x123456", b"0x", b"0x,", b"expected hex digit"),
            ("overflow", b"0xabcdef", b"0x100000000", b"0x100", b"literal overflow")):
        data = WRAPPER.replace(old, new)
        yield name, h.bundle(data, entries), h.diagnostic(data.index(mark), reason)
    wrong = (b"struct copy {unsigned a,b;};\n" +
             WRAPPER.replace(b"struct tui_style", b"struct copy"))
    yield "tag", h.bundle(wrong, entries), h.diagnostic(wrong.rindex(b"copy"), b"incompatible record")


# The reference entry owns 32 stack bytes at a non-null, aligned address.
# Count visits there, compare all 64 bits and leave a poisoned void result.
# The wrapper saves RBP and allocates 16 bytes. Two calls cost 16 more.
ENTRY = """.text
.globl start
start:
    subq $32, %rsp
    movq %rsp, %rdi
    movq $0, (%rsp)
    call clear_grid
    cmpq $1, (%rsp)
    jne failed
    addq $32, %rsp
    int $0x80
    ud2
failed:
    movq $-1, %rax
    int $0x80
    ud2
.globl tui_clear
tui_clear:
    leaq 40(%rsp), %r10
    cmpq %r10, %rdi
    jne failed
    movabsq $0x00abcdef00123456, %r10
    cmpq %r10, %rsi
    jne failed
    incq (%rdi)
    movq $-2, %rax
    retq
"""
