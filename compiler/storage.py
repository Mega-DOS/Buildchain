"""Static storage fixtures and exact failure positions. See README.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
from hashlib import sha256
from struct import pack, unpack_from

import headers as h
from parameters import INCLUDE

# The odd byte forces three padding bytes before the array and four
# more before the eight-aligned record. Revisit both ends in reverse.
PROGRAM = INCLUDE + b"""struct lead { char c; };
static struct lead odd;
static struct tui_cell grid[2000];
static struct tui_screen view;
static long fill(struct tui_cell *a, struct tui_cell *b, struct tui_screen *s) {
    if (a->scalar) return 1;
    if (b->scalar) return 2;
    if (s->rows) return 3;
    a->scalar = 17;
    b->scalar = 42;
    s->rows = 25;
    return 0;
}
static long inspect(const struct tui_cell *a, const struct tui_cell *b,
                    const struct tui_screen *s) {
    return a->scalar * 10000 + b->scalar * 100 + s->rows;
}
long program_main(void) {
    if (fill(grid, &grid[1999], &view)) return -1;
    return inspect(&grid[1999], &grid[0], &view);
}
"""
GRAPH = {b"fill": [], b"inspect": [], b"program_main": [b"fill", b"inspect"]}
ANSWER = 42 * 10000 + 17 * 100 + 25


def check_offsets(text, addresses):
    # Each cell has three 32-bit words. After LEA, add the last index's
    # byte offset only for fill's second and inspect's first argument.
    # Both calls prepare argument two in -16(%rbp) before one in RDI.
    last = bytes.fromhex("48 81 c0") + pack("<i", 1999 * 3 * 4)
    save, first = bytes.fromhex("48 89 45 f0"), bytes.fromhex("48 89 c7")
    grid = [site + 4 for site, base in sorted(addresses) if base == 4]
    tails = (last + save, first, save, last + first)
    if len(grid) != len(tails):
        raise ValueError("Expected four grid offsets")
    for at, tail in zip(grid, tails):
        if not text.startswith(tail, at):
            raise ValueError("Wrong grid offset after LEA")

    # Load s from -24(%rbp) into RCX. Skip the pointer and columns,
    # then read rows twice and write it once with a 32-bit MOV.
    rows = bytes.fromhex("48 8b 4d e8 48 83 c1") + bytes([8 + 4])
    if text.count(rows + b"\x8b\x01") != 2 or text.count(rows + b"\x89\x01") != 1:
        raise ValueError("Wrong rows offset or access")


def check_object(obj, caller=False):
    """Require actual uninitialized COFF storage, local symbols and REL32 uses."""
    size = 24032 if caller else 24040
    expected = {b".B0": 0, b".B1": 24000} if caller else {b".B1": 4, b".B2": 24008}
    if unpack_from("<HH", obj) != (0x8664, 3) or obj[20:25] != b".text":
        raise ValueError("Wrong COFF target or section count")
    if unpack_from("<8s8xII12xI", obj, 60) != (b".bss".ljust(8, b"\0"), size, 0, 0xc0400080):
        raise ValueError("Wrong COFF BSS size, payload or attributes")
    table, count = unpack_from("<II", obj, 8)
    objects = {}
    for i in range(count):
        name, value, section, binding = unpack_from("<8sIH2xB", obj, table + 18*i)
        if section == 2:
            key = name.rstrip(b"\0")
            if binding != 3 or expected.get(key) != value:
                raise ValueError("Wrong storage binding or offset")
            objects[i] = key
    length, raw, reloc, n = unpack_from("<III4xH", obj, 36)
    uses = []
    addresses = []
    for i in range(n):
        site, target, kind = unpack_from("<IIH", obj, reloc + 10*i)
        if target in objects:
            if kind != 4 or obj[raw+site-3:raw+site+4] != b"\x48\x8d\x05" + bytes(4):
                raise ValueError("Expected RIP-relative LEA with a zero addend")
            uses.append(objects[target])
            addresses.append((site, expected[objects[target]]))
    wanted = [b".B0", b".B1"] * 2 if caller else [b".B1"] * 4 + [b".B2"] * 2
    if len(objects) != 2 or sorted(uses) != sorted(wanted):
        raise ValueError("Missing storage references")
    if not caller:
        check_offsets(obj[raw:raw+length], addresses)
    if caller and sha256(obj).hexdigest() != "9fd72faacc229a6131f66e6b19f2d434b659013113514ef75699f2ab2bb776c9":
        raise ValueError("Recheck caller arguments, storage and external relocations")
    return addresses


def check_image(image, obj):
    """BSS starts on the next page, outside all text bytes on disk."""
    pe, = unpack_from("<I", image, 60)
    if unpack_from("<H", image, pe+6)[0] != 2:
        raise ValueError("Wrong PE section count")
    bss = pe + 24 + 240 + 40
    if unpack_from("<8sIIII12xI", image, bss) != (
            b".bss".ljust(8, b"\0"), 24040, 8192, 0, 0, 0xc0000080):
        raise ValueError("Wrong PE storage range or permissions")
    length, code = unpack_from("<I8xI", image, bss - 40 + 8)
    # LD puts a twelve-byte entry before the original .text bytes.
    addresses = check_object(obj)
    check_offsets(image[code+12:code+length], addresses)
    for site, target in addresses:
        disp, = unpack_from("<i", image, code + 12 + site)
        if 4096 + 12 + site + 4 + disp != 8192 + target:
            raise ValueError("Wrong linked storage address")


# Keep CHARMAP's declarations and first guarded call. Insert only
# the observer prototype before the entry and replace the later body.
def caller(core):
    main, entries = h.public_files(core)
    before, after = main.split(b"long program_main", 1)
    data = (before + b"long observe(struct tui_screen *, struct tui_cell *);\n" +
            b"long program_main" + after[:after.index(b"    tui_clear(")] +
            b"    return observe(&screen, cells);\n}\n")
    return data, entries


TAGS = b"struct A {long x;};struct B {long x;};"
SAVED = b"long saved(void){return 7;}\n"


def objects(n):
    return b"".join(b"static struct A a%d;" % i for i in range(n))


def refusals():
    for name, tail, mark, why in (
            ("empty", b"static struct A a[0];", b"0", b"expected array extent"),
            ("unsized", b"static struct A a[];", b"]", b"expected array extent"),
            ("nonzero", b"static struct A a={1};", b"1", b"expected zero initializer"),
            ("tag", b"static struct A a;static struct B a;", b"a;", b"incompatible object"),
            ("extent", b"static struct A a[1];static struct A a;", b"a;", b"incompatible object"),
            ("duplicate", b"static struct A a={};static struct A a={0};",
             b"a=", b"duplicate object"),
            ("function", b"static struct A saved;", b"saved", b"object name conflict"),
            ("overflow", b"static struct A a[536870912];", b"a[", b"object size overflow"),
            ("limit", b"static struct A a[98305];", b"a[", b"storage limit"),
            ("count", objects(17), b"a16", b"object limit"),
            ("pointer", b"static struct A a;long f(struct B *);long g(void){return f(&a);}",
             b"&a", b"incompatible pointer"),
            ("index", b"static struct A a[3];long f(void){return !&a[3];}",
             b"3]", b"invalid array index")):
        data = SAVED + TAGS + tail
        yield name, data, h.diagnostic(data.rindex(mark), why)
