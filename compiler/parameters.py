"""Record parameter fixtures and physical diagnostics. See README.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
from hashlib import sha256

import headers as h

INCLUDE = b"#include <md/executive/tui.h>\n"
# Compile this exact call on host and guest. The host supplies the real
# screen, cell storage and separately compiled public implementation.
WRAPPER = INCLUDE + b"""bool open_grid(struct tui_screen *screen, struct tui_cell *cells) {
    return tui_init(screen, 80, 25, cells, 2000);
}
"""
# The self-contained guest control has its own callee. The two nested
# calls must not clobber either argument or the fifth register.
PROGRAM = INCLUDE + b"""static int dimension(int x) { return x + 1; }
static long measure(const struct tui_screen *s, int x, int y,
                    const struct tui_cell *p, unsigned long count) {
    if (s) return -1;
    if (p) return -2;
    return x * 10000 + y * 100 + count;
}
static long grid(struct tui_screen *s, struct tui_cell *p) {
    return measure(s, dimension(79), dimension(24), p, 2000);
}
long program_main(void) { return grid(0, 0); }
"""
GRAPH = {b"dimension": [], b"measure": [], b"grid": [b"dimension", b"dimension", b"measure"],
         b"program_main": [b"grid"]}
ANSWER = 80 * 10000 + 25 * 100 + 2000


def check_wrapper(asm, obj):
    if (sha256(asm).hexdigest() != "12df4f7e7d77733eaa75b6826686569cc175ee03f2bb5ea7f07658bae0625e1f"
            or sha256(obj).hexdigest() != "d87d59f982fbb457458294c1afce80ca673c60cb4365a101c8f9de4f108af3c1"):
        raise ValueError("Recheck public caller code, registers and relocation")


def prefix(core):
    _, entries = h.public_files(core)
    path, public = entries[0]
    if not public[1613:].startswith(b"enum tui_focus "):
        raise ValueError("Recheck TUI prototype and enum boundary")
    return [(path, public[:1613]), *entries[1:]]


def refusals(entries):
    signature = b"bool tui_init(struct tui_screen *, int, int, struct tui_cell *, unsigned long);"
    saved = INCLUDE + b"long saved(void){return 8;}\n"
    for label, old, new in (
            ("tag", b"screen", b"cell"), ("fourth", b"cell", b"screen"),
            ("const", b"struct tui_screen", b"const struct tui_screen"),
            ("width", b"unsigned long", b"unsigned"), ("arity", b", unsigned long", b"")):
        yield label, h.bundle(saved + signature.replace(old, new), entries), h.diagnostic(
            len(saved) + 5, b"incompatible declaration")
    for label, change, blame, why in (
            ("swapped", b"cells, 80, 25, screen, 2000", b"cells", b"incompatible pointer"),
            ("integer", b"1, 80, 25, cells, 2000", b"1", b"incompatible pointer"),
            ("dynamic", b"screen, 80, 25, cells, size", b"size", b"unsupported fifth argument"),
            ("short", b"screen, 80, 25, cells", b")", b"too few arguments"),
            ("extra", b"screen, 80, 25, cells, 2000, 1", b", 1", b"too many arguments")):
        code = WRAPPER.replace(b"screen, 80, 25, cells, 2000", change)
        if label == "dynamic":
            code = code.replace(b"*cells)", b"*cells, unsigned long size)")
        at = code.index(blame, code.index(b"tui_init("))
        yield label, h.bundle(code, entries), h.diagnostic(at, why)
    for name, call, why in (("aggregate", b"tui_label(0,0,0,0)", b"unsupported record argument"),
                            ("void", b"tui_cursor(0,7,2)", b"unsupported void call")):
        code = saved + b"long test(void){return " + call + b";}"
        yield name, h.bundle(code, entries), h.diagnostic(code.index(call), why)
