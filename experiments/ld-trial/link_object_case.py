"""Shared source fixture for LD's pure linking core.

The linker functions are copied byte-for-byte from ``ld.c`` at import time.
The caller stages one independently packed AMD64 COFF object with REL32 and
ADDR64 relocations, then checks the complete in-memory result before any
stream handling is introduced.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
from pathlib import Path
from struct import pack

from ld_source import default_profile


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


# Fixed answer for this object, laid out independently of LD. The 12-byte
# entry stub and the input call both target .text+18, hence their signed
# displacements of 18-5 and 18-17. Both absolute pointers target 0x40001012.
DOS = (
    pack("<2s13H", b"MZ", 160, 1, 0, 4, 16, 65535, 6, 256, 0, 0, 0, 64, 0)
    + bytes(32) + pack("<I", 192)
    + bytes.fromhex("0e1f ba0e00 b409 cd21 b8014c cd21")
    + b"This program requires Mega-DOS.\r\nYour DOS is insufficiently Mega.\r\n$"
).ljust(160, b"\0") + pack("<8s4H4B12x", b"Mega-DOS", 1, 32, 0, 0x8664, 1, 1, 1, 0)
PE = (
    pack("<4sHH12xHH", b"PE", 0x8664, 4, 240, 0x22)
    + pack("<H2x5IQII", 0x20b, 512, 1024, 16, 4096, 4096, 0x40000000, 4096, 512)
    + pack("<16xII4xH2xQQ", 0x5000, 1024, 0x444d, 16384, 16384)
).ljust(24 + 240, b"\0")
HEADERS = (
    DOS + PE
    + pack("<8sIIII12xI", b".text", 20, 0x1000, 512, 1024, 0x60000020)
    + pack("<8sIIII12xI", b".rdata", 8, 0x2000, 512, 1536, 0x40000040)
    + pack("<8sIIII12xI", b".data", 8, 0x3000, 512, 2048, 0xc0000040)
    + pack("<8sIIII12xI", b".bss", 16, 0x4000, 0, 0, 0xc0000080)
).ljust(1024, b"\0")
TEXT = bytes.fromhex("e8 0d000000 cd80 0f0b cccccc e8 01000000 c3 c3 90")
EXPECTED = HEADERS + TEXT.ljust(512, b"\0") + pack("<Q504x", 0x40001012) * 2


def _bytes(name, data):
    values = b",".join(str(value).encode() for value in data)
    return b"static const uint8_t " + name + b"[] = {" + values + b"};\n"


LIMITS = default_profile(LD[LD.index(b"enum { LIMIT"):LD.index(b"static uint8_t obj")])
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
    + _bytes(b"expected", EXPECTED)
    + b"""long program_main(void) {
    for (unsigned i = 0; i < sizeof input; ++i) obj[i] = input[i];
    length = sizeof input;
    const char *why = link_object();
    if (why) return 1;
    if (output != sizeof expected) return 2;
    for (unsigned j = 0; j < sizeof expected; ++j) if (image[j] != expected[j]) return 3;
    if (sections[CODE].rva != 0x100c || sections[CONST].rva != 0x2000) return 7;
    if (sections[DATA].rva != 0x3000 || sections[ZERO].rva != 0x4000) return 8;
    if (where || culprit || site || range || value != 1) return 9;
    return 0;
}
"""
)
