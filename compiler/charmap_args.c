// compiler/charmap_args.c | Observe the host client's calls before clipping.
// Link separately from the ordinary check. Forward valid calls to the
// installed TUI and inspect the client's static screen after it returns.
// See README.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <md/executive/tui.h>

long program_main(void);
int check_records(struct tui_rect, struct tui_text, struct tui_style, struct tui_cell,
                  struct tui_screen, const char *, struct tui_cell *);
extern typeof(tui_label) __real_tui_label;
extern typeof(tui_cursor) __real_tui_cursor;

static struct tui_screen *screen;
static int failure;
static bool positioned;

// Keep the first diagnostic even if the caller ignores a false result.
static bool refuse(int reason) {
    if (!failure) failure = reason;
    return false;
}

bool __wrap_tui_label(struct tui_screen *s, struct tui_rect r, struct tui_text t,
                      struct tui_style style) {
    if (screen || !s || !s->cells || s->columns != 80 || s->rows != 25)
        return refuse(10);
    screen = s;
    if (t.length != 3) return refuse(11);
    const unsigned char *p = (const unsigned char *)t.bytes;
    if (!p || p[0] != 0xe2 || p[1] != 0x94 || p[2] != 0x8c) return refuse(12);
    if (r.x != 7 || r.y != 2 || r.width != 1 || r.height != 1) return refuse(13);
    if (style.ink != 0x101020 || style.paper != 0xffe280) return refuse(14);
    return __real_tui_label(s, r, t, style);
}

void __wrap_tui_cursor(struct tui_screen *s, int32_t x, int32_t y) {
    if (positioned || !screen || s != screen || x != 7 || y != 2) {
        refuse(15);
        return;
    }
    positioned = true;
    __real_tui_cursor(s, x, y);
}

int main(void) {
    long result = program_main();
    if (failure) return failure;
    if (!positioned || !screen->cursor_visible || screen->cursor_x != 7 ||
        screen->cursor_y != 2) return 16;

    // Check both neighbours and every other cell, including their colours.
    for (size_t i = 0; i < 2000; ++i) {
        const struct tui_cell *cell = &screen->cells[i];
        if (i == 167) {
            if (cell->scalar != 0x250c || cell->style.ink != 0x101020 ||
                cell->style.paper != 0xffe280) return 17;
        } else if (cell->scalar != ' ' || cell->style.ink != 0xaabbcc ||
                   cell->style.paper != 0x101020) return 18;
    }
    if (result != 0x250c) return 19;

    // Use unequal extents and a count wider than 32 bits only for the
    // separate ABI probe. This synthetic span is never read or sent to TUI.
    struct tui_screen snapshot = *screen;
    const char *bytes = "abc";
    return check_records((struct tui_rect){-17, 6, 4, 3},
                         (struct tui_text){bytes, 0x100000003ULL},
                         screen->cells[167].style, screen->cells[167], snapshot,
                         bytes, screen->cells);
}
