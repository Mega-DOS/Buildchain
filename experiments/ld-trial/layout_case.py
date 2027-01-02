"""Shared source fixture for LD's next compiler increment.

The helpers and ``layout`` itself are copied byte-for-byte from ld.c at
import time. Both compiler trials therefore exercise one workload rather
than maintaining similar handwritten extracts.
"""
from pathlib import Path

from ld_source import default_profile


HERE = Path(__file__).resolve().parent
LD = (HERE.parent / "ld/ld.c").read_bytes()


def _through(start, marker):
    at = LD.index(start)
    end = LD.index(marker, at) + len(marker)
    return LD[at:end] + b"\n"


LIMITS = default_profile(_through(b"enum { LIMIT", b"TABLE = OPT + 240 };"))
SECTIONS = LD[LD.index(b"enum kind"):LD.index(b"struct symbol")]
ALIGN = _through(b"static unsigned align(", b" }")
WRITE_LE = LD[LD.index(b"static void write_le("):LD.index(b"static const char *read_sections")]
LAYOUT = LD[LD.index(b"static const char *layout("):LD.index(
    b"// Validate names before echoing", LD.index(b"static const char *layout("))]

SOURCE = (b"typedef unsigned char uint8_t; typedef unsigned long uint64_t;\n"
          + LIMITS
          + b"static const uint8_t obj[] = {17,34,51,68};\n"
            b"static uint8_t image[LIMIT + 4096];\n"
            b"static unsigned output;\n"
          + SECTIONS + ALIGN + WRITE_LE + LAYOUT
          + b"""long program_main(void) {
    struct section *s = by_index[1] = &sections[CODE];
    s->size = 4;
    s->raw = 0;
    if (layout(1, 16384)) return 1;
    if (output != 1024) return 2;
    if (sections[CODE].file != 524) return 3;
    if (sections[CODE].rva != TEXT + PREFIX) return 4;
    if (image[PE+6] != 1) return 5;
    if (image[OPT+4] != 0) return 6;
    if (image[524] != 17 || image[525] != 34) return 7;
    if (image[526] != 51 || image[527] != 68) return 8;
    return 0;
}
""")
