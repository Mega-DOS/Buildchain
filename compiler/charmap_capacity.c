// compiler/charmap_capacity.c | Shorten the real client's cell destination once.
// Link with the installed TUI members. Only the host test intercepts tui_init.
// See README.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <md/executive/tui.h>

long program_main(void);
extern typeof(tui_init) __real_tui_init;

static struct tui_screen *screen;
static struct tui_cell *cells;
static unsigned calls;
static bool invalid;

bool __wrap_tui_init(struct tui_screen *s, int32_t columns, int32_t rows,
                     struct tui_cell *storage, size_t capacity) {
    ++calls;
    if (!s || !storage || columns != 80 || rows != 25 || capacity != 2000 ||
        (calls > 1 && (screen != s || cells != storage))) {
        invalid = true;
        return false;
    }
    screen = s;
    cells = storage;
    return __real_tui_init(s, columns, rows, storage, capacity - (calls == 2));
}

int main(void) {
    if (program_main() != 0x250c || invalid || calls != 1) return 1;
    // Save the entire previous frame, including both ends of the array.
    static struct tui_cell saved[2000];
    unsigned char descriptor[sizeof *screen];
    __builtin_memcpy(saved, cells, sizeof saved);
    __builtin_memcpy(descriptor, screen, sizeof descriptor);
    if (program_main() != -1 || invalid || calls != 2) return 2;
    if (__builtin_memcmp(saved, cells, sizeof saved) ||
        __builtin_memcmp(descriptor, screen, sizeof descriptor)) return 3;
    if (program_main() != 0x250c || invalid || calls != 3) return 4;
    if (!screen->cursor_visible || screen->cursor_x != 7 || screen->cursor_y != 2 ||
        __builtin_memcmp(saved, cells, sizeof saved)) return 5;
    return 0;
}
