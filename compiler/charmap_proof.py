"""compiler/charmap_proof.py | Check the helper on either side of guest AS.

Only the layout helper is in production CC's subset. The independent
caller below runs under the existing reference link. See README.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
from pathlib import Path
from struct import pack

HERE = Path(__file__).resolve().parent
HELPER = HERE / "glyph_column.c"
CALLER = HERE / "charmap.c"

# Each CALL starts aligned. Keep RSP and the first result in nonvolatile
# registers. The two calls take 48 bytes each, never simultaneously.
ENTRY = """.text
.globl start
start:
    movq %rsp, %r12
    movl $3, %edi
    call glyph_column
    movl %eax, %ebx
    movl $39, %edi
    call glyph_column
    cmpq %r12, %rsp
    jne failed
    cmpl $7, %ebx
    jne failed
    cmpl $79, %eax
    jne failed
    movl %eax, %eax
    int $0x80
    ud2
failed:
    movq $-1, %rax
    int $0x80
    ud2
"""


def check_helper(obj):
    # PUSH RBP, establish the 32-byte frame, take EDI as unsigned,
    # use only -8 and -16, multiply by two and add one at int width,
    # sign-extend the int result, LEAVE and RET. No calls or red zone.
    code = bytes.fromhex(
        "55 4889e5 4883ec20 4889f8 89c0 488945f8 488b45f8 "
        "488945f0 48c7c002000000 89c0 4889c1 488b45f0 480fafc1 89c0 "
        "488945f0 48c7c001000000 89c0 4889c1 488b45f0 4801c8 89c0 4863c0 c9 c3")
    # One external definition at .text+0. No entry, imports or fixups.
    expected = (pack("<HHIIIHH", 0x8664, 2, 0, 116+len(code), 1, 0, 0)
                + pack("<8s8xII12xI", b".text", len(code), 100, 0x60300020)
                + pack("<8s8xII12xI", b".mdabi", 16, 100+len(code), 0x100800)
                + code + b"MD0-SYSV-LP64-NR"
                + pack("<II4xH2xBB", 0, 4, 1, 2, 0)
                + pack("<I", 17) + b"glyph_column\0")
    if obj != expected:
        raise ValueError("Expected one ABI 0 definition of glyph_column with its fixed frame")


def refusals():
    # The two actual CHARMAP files are fed to CC without modification.
    caller = CALLER.read_bytes()
    yield "caller", caller, caller.index(b"#include"), "expected type"
    before = HELPER.read_bytes()
    for name, extra, why in (
            ("duplicate", b"int glyph_column(unsigned x){return 0;}", "duplicate function"),
            ("conflict", b"int glyph_column(int);", "incompatible declaration")):
        yield name, before + extra, len(before) + 4, why
    src = b"int f(void);long g(void){return f();}\r\nint f(void){return 1;}"
    yield "late", src, src.rindex(b"f("), "definition after import unsupported"
