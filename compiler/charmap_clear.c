// compiler/charmap_clear.c | Public by-value call for the independent witness.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
#include <md/executive/tui.h>

long clear_grid(struct tui_screen *s) {
    tui_clear(s, (struct tui_style){0x123456, 0xabcdef});
    return 73;
}
