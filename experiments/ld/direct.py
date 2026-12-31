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


# Call through all four objects. The two library functions are separate
# ordinary AS inputs, with a second reference to glyph in writable data.
BRIDGE = PROGRAM + b""".text
.globl helper
.extern draw
helper:
 pushq %rbp
 movq %rsp, %rbp
 call draw
 addq $3, %rax
 leave
 retq
"""

DRAW = PROGRAM + b""".text
.globl draw
.extern glyph
draw:
 pushq %rbp
 movq %rsp, %rbp
 call glyph
 addq $2, %rax
 leave
 retq
.data
.quad glyph+1
"""

GLYPH = PROGRAM + b""".text
.globl glyph
glyph:
 movq $37, %rax
 retq
"""

FOUR = (CALLER, BRIDGE, DRAW, GLYPH)
LIMIT = 128 * 1024
FILL = LIMIT - 24 - (380 + 197 + 255 + 162)


def padded_caller(extra=0):
    # Extend an existing section so every extra byte costs one input byte.
    return CALLER.replace(b".bss", f".zero {FILL + extra}\n.bss".encode())


def four_image(padding=0):
    # Shortest first. Offsets from the PE entry are 12 (glyph), 20
    # (helper), 36 (draw) and 52 (program_main). REL32 is relative to
    # the next instruction, including for the two backwards calls.
    text = bytes.fromhex(
        "e8 2f000000 cd80 0f0b cccccc "
        "48c7c0 25000000 c3 "
        "55 4889e5 e8 07000000 4883c003 c9 c3 00 "
        "55 4889e5 e8 dfffffff 4883c002 c9 c3 00 "
        "55 4889e5 e8 d7ffffff c9 c3")
    # draw stores glyph+1. The caller stores a pointer to its local
    # .bss, which moves when the exact-fit input grows .data to 32 pages.
    cell = 0x40003000 + ((16 + padding + 4095) // 4096) * 4096
    data = pack("<QQ", 0x4000100d, cell) + bytes(padding)
    return _image([(b".text", text, len(text), 0x60000020),
                   (b".rdata", pack("<Q", 0x4000101c), 8, 0x40000040),
                   (b".data", data, len(data), 0xc0000040),
                   (b".bss", b"", 3, 0xc0000080)], 4096, 16384)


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


def four_failures(caller, bridge, draw, glyph):
    stream = counted(caller, bridge, draw, glyph)
    yield "truncated", stream[:-1], b"member extent input 4"
    yield "short-length", stream[:-len(glyph)-1], b"member length input 4"
    yield "five", changed(stream, 4, pack("<I", 5)), b"MDL0 count"
    yield "three", changed(stream, 4, pack("<I", 3)), b"MDL0 trailing bytes"
    # Keep a complete one-section COFF with no .mdabi header or data.
    bare = (pack("<HHIIIHH", 0x8664, 1, 0, 68, 1, 0, 0)
            + pack("<8s8xII12xI", b".text", 8, 60, 0x60300020)
            + glyph[100:108] + glyph[140:])
    yield "no-record", counted(caller, bridge, draw, bare), b"object bounds input 4"
    # A complete legacy COFF is usable raw but cannot stand in for an
    # ordinary declaration, even when the other three objects qualify.
    legacy = (changed(glyph[:108], 8, pack("<I", 124))
              + b"MD0-SYSV-LP64-NR" + glyph[140:])
    yield "legacy", counted(caller, bridge, draw, changed(legacy, 76, pack("<I", 16))), b"program ABI input 4"
    # A private glyph does not supply draw. The failing site is in the
    # third canonical member, irrespective of the supplied position.
    local = changed(glyph, 140+16, b"\x03")
    yield "private", counted(caller, bridge, local, draw), b"unresolved symbol input 4 OBJECT .text+5 glyph"
    yield "omitted", counted(draw, bridge, caller), b"unresolved symbol input 1 OBJECT .text+5 glyph"
    # The shorter glyph object is visited before the renamed helper.
    clash = bridge.replace(b"helper\0\0", b"glyph\0\0\0")
    yield "duplicate", counted(caller, clash, draw, glyph), b"duplicate definition input 2 and input 4 glyph"
    yield "reverse-duplicate", counted(glyph, draw, clash, caller), b"duplicate definition input 3 and input 1 glyph"
    # The largest object sorts last. Its role must fail before an earlier
    # duplicate can be diagnosed in the symbol pass.
    kernel = caller.replace(RECORD, changed(RECORD, 18, b"\x08"))
    yield "precedence", counted(glyph, clash, draw, kernel), b"program role input 4"
    # Reframe each damaged caller at its actual length. It sorts last
    # even if supplied first. Earlier providers clash or draw needs a
    # private glyph, but the member-local defect must be reported first.
    table, = unpack_from("<I", caller, 8)
    fixups, = unpack_from("<I", caller, 44)
    duplicate = (clash, draw, glyph)
    unresolved = (bridge, draw, local)
    for label, bad, rest, reason in (
            ("strings", caller[:-1], duplicate, "string table input {}"),
            ("class", changed(caller, table+16, b"\xff"), duplicate, "symbol class input {}"),
            ("kind", changed(caller, fixups+8, b"\xff"), unresolved,
             "relocation kind input {} OBJECT .text+5 helper"),
            ("site", changed(caller, fixups, pack("<I", 8)), unresolved,
             "relocation site input {} OBJECT .text+8 helper"),
            ("index", changed(caller, fixups+4, pack("<I", 3)), unresolved,
             "symbol index input {} OBJECT .text+5")):
        yield label, counted(bad, *rest), reason.format(1).encode()
        yield label+"-reverse", counted(*reversed(rest), bad), reason.format(4).encode()
    for i in range(4):
        group = [caller, bridge, draw, glyph]
        group[i] = group[i].replace(RECORD, changed(RECORD, 31, b"\x01"))
        yield f"feature-{i+1}", counted(*group), f"program ABI input {i+1}".encode()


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
