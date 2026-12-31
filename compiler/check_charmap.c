// compiler/check_charmap.c | Independent LP64 layout and result checks.
// Compile against Core's installed header on host and AMD64. See README.md.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <md/executive/tui.h>

static_assert(sizeof(size_t) == 8 && sizeof(long) == 8 && sizeof(void *) == 8);
static_assert(sizeof(bool) == 1);
static_assert(sizeof(struct tui_text) == 16 && alignof(struct tui_text) == 8);
static_assert(offsetof(struct tui_text, bytes) == 0 && offsetof(struct tui_text, length) == 8);
static_assert(sizeof(struct tui_style) == 8 && alignof(struct tui_style) == 4);
static_assert(offsetof(struct tui_style, ink) == 0 && offsetof(struct tui_style, paper) == 4);
static_assert(sizeof(struct tui_cell) == 12 && alignof(struct tui_cell) == 4);
static_assert(offsetof(struct tui_cell, scalar) == 0 && offsetof(struct tui_cell, style) == 4);
static_assert(sizeof(struct tui_rect) == 16 && alignof(struct tui_rect) == 4);
static_assert(offsetof(struct tui_rect, x) == 0 && offsetof(struct tui_rect, y) == 4);
static_assert(offsetof(struct tui_rect, width) == 8 && offsetof(struct tui_rect, height) == 12);
static_assert(sizeof(struct tui_screen) == 32 && alignof(struct tui_screen) == 8);
static_assert(offsetof(struct tui_screen, cells) == 0 && offsetof(struct tui_screen, columns) == 8);
static_assert(offsetof(struct tui_screen, rows) == 12 && offsetof(struct tui_screen, cursor_x) == 16);
static_assert(offsetof(struct tui_screen, cursor_y) == 20);
static_assert(offsetof(struct tui_screen, cursor_visible) == 24);

long program_main(void);
int glyph_column(unsigned);

int main(void) {
    for (unsigned slot = 0; slot < 40; ++slot)
        if (glyph_column(slot) != 1 + (int)slot * 2) return 1;
    return program_main() == 0x250c ? 0 : 2;
}
