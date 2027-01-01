"""Full public header and enum recovery cases. See README.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
import headers as h
from parameters import INCLUDE

PROGRAM = INCLUDE + b"""static enum tui_result choose(enum tui_key key) {
    if (key < TUI_F12) return TUI_ACCEPT;
    return TUI_REFUSED;
}
long program_main(void) {
    return choose(TUI_F12) * 1000000 + choose(TUI_TEXT) * 100000 +
           TUI_FIELD * 10000 + TUI_F12 * 100 + sizeof(struct tui_controls) +
           __builtin_offsetof(struct tui_controls, previous) +
           sizeof(struct tui_event) + __builtin_offsetof(struct tui_event, text) +
           sizeof(enum tui_focus) + alignof(enum tui_result);
}
"""
GRAPH = {b"choose": [], b"program_main": [b"choose", b"choose"]}
ANSWER = 5_000_000 + 300_000 + 20_000 + 2500 + 104 + 64 + 24 + 8 + 4 + 4


def sequence(n):
    return b"enum Count {" + b",".join(b"v%d" % i for i in range(n)) + b",};"


def refusals(entries):
    # All changes are outside the supplied public header. Check the last
    # prototype, char pointer type, enum result and unsupported aggregate.
    saved = INCLUDE + b"long saved(void){return 9;}\n"
    for name, tail, mark, why in (
            ("collision", b"enum X { TUI_FIELD };", b"TUI_FIELD", b"enumerator conflict"),
            ("tag", b"struct tui_focus {int x;};", b"tui_focus", b"duplicate tag"),
            ("return", b"enum tui_key tui_input(struct tui_controls *, struct tui_event);",
             b"tui_input", b"incompatible declaration"),
            ("scratch", b"bool tui_open(struct tui_controls *, const char *, size_t, struct tui_text);",
             b"tui_open", b"incompatible declaration"),
            ("last", b"void tui_entry(struct tui_screen *, struct tui_rect, struct tui_controls *,"
             b"struct tui_style);", b"tui_entry", b"incompatible declaration"),
            ("aggregate", b"long f(void){return tui_input(0, 0);}",
             b"tui_input", b"unsupported record argument")):
        yield name, h.bundle(saved + tail, entries), h.diagnostic(len(saved) + tail.index(mark), why)
    for name, source, mark, why in (
            ("explicit", b"enum X { A, B=4 };", b"=", b"unexpected token"),
            ("limit", sequence(65), b"v64", b"enumerator limit")):
        yield name, h.bundle(h.INCLUDE + h.SIMPLE, [(b"a", source)]), h.diagnostic(
            source.index(mark), why, b"a")
