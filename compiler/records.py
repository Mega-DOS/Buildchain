"""compiler/records.py | Public record prefix and independent layout cases.

See README.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
import headers as h

# Cell 167 is the eighth column of row two on an 80-column screen.
# Each cell has a scalar and two colours, all 32 bits. Paper is last.
PAPER = ((2 * 80 + 7) * 3 + 2) * 4
CLIENT = b"""#include <md/executive/tui.h>
long program_main(void) {
    if (sizeof(struct tui_text) - 16) return -1;
    if (__builtin_offsetof(struct tui_text, length) - 8) return -2;
    if (alignof(struct tui_screen) - 8) return -3;
    if (sizeof(struct tui_screen) - 32) return -4;
    if (__builtin_offsetof(struct tui_screen, cursor_visible) - 24) return -5;
    if (__builtin_offsetof(struct tui_rect, height) - 12) return -6;
    return 167 * sizeof(struct tui_cell) + __builtin_offsetof(struct tui_cell, style)
           + __builtin_offsetof(struct tui_style, paper);
}
"""


def public_prefix(core):
    """The first five complete definitions, ending before the first prototype."""
    _, entries = h.public_files(core)
    path, public = entries[0]
    if not public[972:].startswith(b"bool tui_init("):
        raise ValueError("Recheck the public record boundary")
    return [(path, public[:972]), *entries[1:]]


def refusals():
    # Enter a different header after staging one complete function.
    main = b"long saved(void){return 8;}\r\n" + h.INCLUDE + h.SIMPLE
    for name, source, token, why in (
            ("duplicate", b"struct A { int x, y; char x; };", b"x", b"duplicate field"),
            ("redefined", b"struct A {int x;}; struct A {long x;};", b"A", b"duplicate tag"),
            ("empty", b"struct A {};", b"}", b"empty record"),
            ("recursive", b"struct A {struct A *next, value;};", b"value", b"incomplete record"),
            ("unknown", b"struct A {struct B x;};", b"B", b"unknown tag"),
            ("pointer", b"struct A {const char **data;};", b"*", b"expected identifier"),
            ("extent", b"struct A {int a[3];};", b"[", b"unexpected token"),
            ("missing", b"struct A {int x;}\r\nlong f(void);", b"long", b"unexpected token"),
            ("field", b"struct A {int x;}; long f(void){return __builtin_offsetof(struct A,y);}",
             b"y", b"unknown field"),
            ("tag", b"long f(void){return sizeof(struct A);}", b"A", b"unknown tag")):
        yield name, h.bundle(main, [(b"a", source)]), h.diagnostic(source.rindex(token), why, b"a")
