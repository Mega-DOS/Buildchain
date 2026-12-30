"""Independent inputs and byte expectations for LD's direct-object test.

See README.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
from struct import pack, unpack_from
from tools.build.program import _image


PROGRAM = b".role program\n"
# Spec 04 A2. Pack independently of the assembler and the PE writer.
RECORD = pack("<8sHHHHBBBBIII", b"Mega-DOS", 1, 32, 0, 0x8664, 1, 1, 1, 0, 0, 0, 0)

CALLER = PROGRAM + b""".text
.globl program_main
.extern helper
program_main:
 pushq %rbp
 movq %rsp, %rbp
 call helper
 leave
 retq
.rdata
.quad helper+8
.data
.quad cell
.bss
cell:
.zero 3
"""

HELPER = PROGRAM + b""".text
.globl helper
.extern unused_declaration_without_demand
helper:
 movq $42, %rax
 retq
.rdata
.quad cell-1
.data
.quad cell+2
.bss
cell:
.zero 2
"""

THIRD = PROGRAM + b""".text
.globl extra
.extern program_main
extra:
 pushq %rbp
 movq %rsp, %rbp
 call program_main
 leave
 retq
"""


def counted(*objects):
    return b"MDL0" + pack("<I", len(objects)) + b"".join(
        pack("<I", len(obj)) + obj for obj in objects)


def expected(third=False, answer=42):
    # The third object is shortest. Caller and helper have independent
    # local cells and each contribution starts at its own AS alignment.
    stub = bytes.fromhex("e8 07000000 cd80 0f0b cccccc")
    if third:
        stub = bytes.fromhex("e8 13000000 cd80 0f0b cccccc 55 4889e5 e8 03000000 c9 c3 00")
    caller = bytes.fromhex("55 4889e5 e8 03000000 c9 c3 00")
    helper = bytes.fromhex("48c7c0") + pack("<i", answer) + b"\xc3"
    text = stub + caller + helper
    address = 0x40001000 + len(stub) + len(caller)
    return _image([(b".text", text, len(text), 0x60000020),
                   (b".rdata", pack("<QQ", address + 8, 0x40004007), 16, 0x40000040),
                   (b".data", pack("<QQ", 0x40004000, 0x4000400a), 16, 0xc0000040),
                   (b".bss", b"", 10, 0xc0000080)], 4096, 16384)


def changed(obj, at, data):
    return obj[:at] + data + obj[at + len(data):]


def failures(caller, helper, third):
    fixups, = unpack_from("<I", caller, 44)
    data, = unpack_from("<I", caller, 120)
    yield "missing", counted(caller, third), b"unresolved symbol input 1 OBJECT .text+5 helper"
    yield "duplicate", counted(helper, caller, helper), b"duplicate definition input 3 and input 1 helper"
    yield "abi", counted(caller, helper.replace(RECORD, changed(RECORD, 14, b"\x00"))), b"program ABI input 2"
    # Sort order differs from input order. Check unused contributions too.
    for i in range(3):
        for label, offset, value, message in (
                ("kernel", 18, 8, "program role"),
                ("widened", 18, 9, "program role"),
                ("feature", 31, 1, "program ABI")):
            group = [caller, helper, third]
            group[i] = group[i].replace(RECORD, changed(RECORD, offset, bytes([value])))
            yield f"{label}-{i+1}", counted(*group), f"{message} input {i+1}".encode()
    yield "truncated", counted(caller, helper)[:-1], b"member extent input 2"
    yield "site", counted(changed(caller, fixups, pack("<I", 8)), helper), b"relocation site input 1"
    yield "index", counted(changed(caller, fixups+4, pack("<I", 3)), helper), b"symbol index input 1"
    yield "overflow", counted(changed(caller, 225, pack("<i", 2147483647)), helper), b"REL32 range input 1"
    yield "underflow", counted(changed(caller, data, pack("<q", -0x40004001)), helper), b"ADDR64 range input 1"
    yield "workspace", counted(caller, changed(helper, 156, pack("<I", 768*1024))), b"section limit input 2"
