// compiler/charmap.c | One counted glyph in a client-owned 80 by 25 grid.
// Only the installed public interface is visible. See README.md.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <md/executive/tui.h>

int glyph_column(unsigned slot);

static struct tui_cell cells[2000];
static struct tui_screen screen;

long program_main(void) {
    if (!tui_init(&screen, 80, 25, cells, 2000)) return -1;
    tui_clear(&screen, (struct tui_style){0xaabbcc, 0x101020});
    int x = glyph_column(3);
    struct tui_rect at = {x, 2, 1, 1};
    struct tui_text glyph = {"\xe2\x94\x8c", 3};
    if (!tui_label(&screen, at, glyph, (struct tui_style){0x101020, 0xffe280})) return -2;
    tui_cursor(&screen, x, 2);
    if (!screen.cursor_visible || screen.cursor_x != 7 || screen.cursor_y != 2) return -3;
    if (cells[166].scalar != ' ' || cells[168].scalar != ' ') return -4;
    if (cells[167].style.ink != 0x101020 || cells[167].style.paper != 0xffe280) return -5;
    return cells[167].scalar;
}
