// compiler/charmap_abi.c | Independent host LP64 record checks for CHARMAP.
// See README.md. This extra call exercises copies of the screen and cell.
// The public label call itself only passes rectangle, text and style by value.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <md/executive/tui.h>

// check_charmap.c already checks every offset, size and alignment. A narrower
// last member or a change of signedness can leave all of those intact.
#define FIELD(tag, member, type) \
    static_assert(_Generic(((struct tag *)0)->member, type: 1, default: 0), #tag "." #member)

FIELD(tui_text, bytes, const char *);
FIELD(tui_text, length, size_t);
FIELD(tui_style, ink, uint32_t);
FIELD(tui_style, paper, uint32_t);
FIELD(tui_rect, x, int32_t);
FIELD(tui_rect, y, int32_t);
FIELD(tui_rect, width, int32_t);
FIELD(tui_rect, height, int32_t);
FIELD(tui_cell, scalar, uint32_t);
FIELD(tui_cell, style, struct tui_style);
FIELD(tui_screen, cells, struct tui_cell *);
FIELD(tui_screen, columns, int32_t);
FIELD(tui_screen, rows, int32_t);
FIELD(tui_screen, cursor_x, int32_t);
FIELD(tui_screen, cursor_y, int32_t);
FIELD(tui_screen, cursor_visible, bool);

// Read the incoming bytes at fixed LP64 offsets, independently of the
// caller's field accesses. Never compare padding or dereference a copy of
// an unchecked pointer. Compare each scalar in the host's own byte order.
#define MATCH(record, offset, type, value) \
    (__builtin_memcmp((const unsigned char *)&(record) + (offset), \
                      &(type){value}, sizeof(type)) == 0)

int check_records(struct tui_rect rect, struct tui_text text, struct tui_style style,
                  struct tui_cell cell, struct tui_screen screen,
                  const char *bytes, struct tui_cell *cells) {
    if (!MATCH(rect, 0, int32_t, -17) || !MATCH(rect, 4, int32_t, 6) ||
        !MATCH(rect, 8, int32_t, 4) || !MATCH(rect, 12, int32_t, 3)) return 20;
    if (!MATCH(text, 0, const char *, bytes) ||
        !MATCH(text, 8, uint64_t, 0x100000003ULL)) return 21;
    if (!MATCH(style, 0, uint32_t, 0x101020) ||
        !MATCH(style, 4, uint32_t, 0xffe280)) return 22;
    if (!MATCH(cell, 0, uint32_t, 0x250c) || !MATCH(cell, 4, uint32_t, 0x101020) ||
        !MATCH(cell, 8, uint32_t, 0xffe280)) return 23;
    if (!MATCH(screen, 0, struct tui_cell *, cells) ||
        !MATCH(screen, 8, int32_t, 80) || !MATCH(screen, 12, int32_t, 25) ||
        !MATCH(screen, 16, int32_t, 7) || !MATCH(screen, 20, int32_t, 2) ||
        !MATCH(screen, 24, bool, true)) return 24;
    return 0;
}
