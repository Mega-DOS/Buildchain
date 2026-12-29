"""Shared source fixture for LD's pure linking core.

The linker functions are copied byte-for-byte from ``ld.c`` at import time.
The caller stages one independently packed AMD64 COFF object with REL32 and
ADDR64 relocations, then checks the complete in-memory result before any
stream handling is introduced.
"""
from pathlib import Path
from struct import pack


HERE = Path(__file__).resolve().parent
LD = (HERE.parent / "ld/ld.c").read_bytes()
ABI = b"MD0-SYSV-LP64-NR"


def _section(name, size, raw, fixups, count, attributes):
    return pack("<8s8xIII4xH2xI", name, size, raw, fixups, count, attributes)


# Five section rows end at byte 220. Four raw payloads end at byte 260;
# three relocation rows then precede one symbol and its long-name table.
# The text relocation calls the same program_main symbol used by both ADDR64
# sites. None of these bytes comes from AS or the linker under test.
CODE = bytes.fromhex("e8 00000000 c3 c3 90")
TABLE = 290
OBJECT = (
    pack("<HHIIIHH", 0x8664, 5, 0, TABLE, 1, 0, 0)
    + _section(b".text", len(CODE), 220, 260, 1, 0x60300020)
    + _section(b".rdata", 8, 228, 270, 1, 0x40400040)
    + _section(b".data", 8, 236, 280, 1, 0xC0400040)
    + _section(b".bss", 16, 0, 0, 0, 0xC0400080)
    + _section(b".mdabi", len(ABI), 244, 0, 0, 0x00100800)
    + CODE + bytes(16) + ABI
    + pack("<IIH", 1, 0, 4)
    + pack("<IIH", 0, 0, 1)
    + pack("<IIH", 0, 0, 1)
    + pack("<IIIhHBB", 0, 4, 6, 1, 0, 2, 0)
    + pack("<I", 17) + b"program_main\0"
)


def _bytes(name, data):
    values = b",".join(str(value).encode() for value in data)
    return b"static const uint8_t " + name + b"[] = {" + values + b"};\n"


LIMITS = LD[LD.index(b"enum { LIMIT"):LD.index(b"static uint8_t obj")]
RECORDS = LD[LD.index(b"enum kind"):LD.index(b"static unsigned align(")]
CORE = LD[LD.index(b"static unsigned align("):LD.index(b"static bool send(")]

SOURCE = (
    b"typedef unsigned char uint8_t; typedef unsigned long uint64_t;\n"
    b"typedef int int32_t; typedef long int64_t;\n"
    b"enum { INT32_MIN = -2147483647 - 1, INT32_MAX = 2147483647 };\n"
    + LIMITS
    + b"static uint8_t obj[LIMIT];\n"
      b"static uint8_t image[LIMIT + 4096];\n"
      b"static unsigned length;\n"
      b"static unsigned output;\n"
    + RECORDS
    + CORE
    + _bytes(b"input", OBJECT)
    + b"""long program_main(void) {
    for (unsigned i = 0; i < sizeof input; ++i) obj[i] = input[i];
    length = sizeof input;
    const char *why = link_object();
    if (why) return 1;
    if (output != 2560 || image[PE+6] != 4) return 2;
    if (image[1024] != 0xe8 || image[1025] != 13 || image[1029] != 0xcd) return 3;
    if (image[1036] != 0xe8 || image[1037] != 1 || image[1041] != 0xc3) return 4;
    if (image[1536] != 0x12 || image[1537] != 0x10 || image[1539] != 0x40) return 5;
    if (image[2048] != 0x12 || image[2049] != 0x10 || image[2051] != 0x40) return 6;
    if (sections[CODE].rva != 0x100c || sections[CONST].rva != 0x2000) return 7;
    if (sections[DATA].rva != 0x3000 || sections[ZERO].rva != 0x4000) return 8;
    if (where || culprit || site || range || value != 1) return 9;
    return 0;
}
"""
)
