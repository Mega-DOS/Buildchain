// compiler/charmap_interface.c | Compile-only checks against the installed TUI.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <md/executive/tui.h>

#define IS(expr, type) _Generic((expr), type: 1, default: 0)
#define ENUM(tag) static_assert(sizeof(enum tag) == 4 && alignof(enum tag) == 4 && \
                                IS((enum tag)0, unsigned int), #tag " representation")
#define VALUE(name, n) static_assert(IS(name, int) && (name) == (n), #name)

ENUM(tui_focus);
VALUE(TUI_LIST, 0); VALUE(TUI_MENU, 1); VALUE(TUI_FIELD, 2);

ENUM(tui_key);
VALUE(TUI_TEXT, 0); VALUE(TUI_LEFT, 1); VALUE(TUI_RIGHT, 2);
VALUE(TUI_UP, 3); VALUE(TUI_DOWN, 4); VALUE(TUI_HOME, 5); VALUE(TUI_END, 6);
VALUE(TUI_PAGE_UP, 7); VALUE(TUI_PAGE_DOWN, 8); VALUE(TUI_BACKSPACE, 9);
VALUE(TUI_DELETE, 10); VALUE(TUI_TAB, 11); VALUE(TUI_ENTER, 12); VALUE(TUI_ESCAPE, 13);
VALUE(TUI_F1, 14); VALUE(TUI_F2, 15); VALUE(TUI_F3, 16); VALUE(TUI_F4, 17);
VALUE(TUI_F5, 18); VALUE(TUI_F6, 19); VALUE(TUI_F7, 20); VALUE(TUI_F8, 21);
VALUE(TUI_F9, 22); VALUE(TUI_F10, 23); VALUE(TUI_F11, 24); VALUE(TUI_F12, 25);

ENUM(tui_result);
VALUE(TUI_IGNORED, 0); VALUE(TUI_CHANGED, 1); VALUE(TUI_COMMAND, 2);
VALUE(TUI_ACCEPT, 3); VALUE(TUI_CANCEL, 4); VALUE(TUI_REFUSED, 5);

#define RECORD(tag, size) \
    static_assert(sizeof(struct tag) == (size) && alignof(struct tag) == 8, #tag)
#define FIELD(tag, member, offset, type) \
    static_assert(offsetof(struct tag, member) == (offset) && \
                  IS(&((struct tag *)0)->member, type *), #tag "." #member)

// C also accepts the compatible integer type for each enum. That integer
// matches BOTH tags, whereas two distinct enum types do not match each other.
#define NAMED(tag, member, other) \
    static_assert(!IS(((struct tag *)0)->member, enum other), #tag "." #member)

RECORD(tui_items, 16);
FIELD(tui_items, labels, 0, const struct tui_text *);
FIELD(tui_items, count, 8, size_t);

RECORD(tui_controls, 104);
FIELD(tui_controls, menu, 0, struct tui_items);
FIELD(tui_controls, list, 16, struct tui_items);
FIELD(tui_controls, choice, 32, size_t);
FIELD(tui_controls, selected, 40, size_t);
FIELD(tui_controls, first, 48, size_t);
FIELD(tui_controls, page_rows, 56, int32_t);
FIELD(tui_controls, focus, 60, enum tui_focus);
FIELD(tui_controls, previous, 64, enum tui_focus);
NAMED(tui_controls, focus, tui_key);
NAMED(tui_controls, previous, tui_key);
FIELD(tui_controls, draft, 72, char *);
FIELD(tui_controls, capacity, 80, size_t);
FIELD(tui_controls, length, 88, size_t);
FIELD(tui_controls, cursor, 96, size_t);

RECORD(tui_event, 24);
FIELD(tui_event, key, 0, enum tui_key);
NAMED(tui_event, key, tui_focus);
FIELD(tui_event, text, 8, struct tui_text);

#define FUNCTION(name, result, ...) \
    static_assert(IS(&name, result (*)(__VA_ARGS__)), #name)

FUNCTION(tui_init, bool, struct tui_screen *, int32_t, int32_t, struct tui_cell *, size_t);
FUNCTION(tui_clear, void, struct tui_screen *, struct tui_style);
FUNCTION(tui_fill, void, struct tui_screen *, struct tui_rect, struct tui_style);
FUNCTION(tui_border, void, struct tui_screen *, struct tui_rect, struct tui_style);
FUNCTION(tui_label, bool, struct tui_screen *, struct tui_rect, struct tui_text, struct tui_style);
FUNCTION(tui_cursor, void, struct tui_screen *, int32_t, int32_t);
FUNCTION(tui_controls_init, bool, struct tui_controls *, struct tui_items, struct tui_items, int32_t);
FUNCTION(tui_open, bool, struct tui_controls *, char *, size_t, struct tui_text);
FUNCTION(tui_input, enum tui_result, struct tui_controls *, struct tui_event);
static_assert(!IS(&tui_input, enum tui_key (*)(struct tui_controls *, struct tui_event)), "tui_input");
FUNCTION(tui_menu, void, struct tui_screen *, struct tui_rect, const struct tui_controls *,
         struct tui_style, struct tui_style);
FUNCTION(tui_list, void, struct tui_screen *, struct tui_rect, const struct tui_controls *,
         struct tui_style, struct tui_style);
FUNCTION(tui_entry, void, struct tui_screen *, struct tui_rect, const struct tui_controls *,
         struct tui_style);
