// compiler/charmap_capacity.c | Inspect the caller before the installed TUI writes.
// See charmap_link.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <md/executive/tui.h>

long program_main(void);
extern typeof(tui_init) __real_tui_init;
// Only the hosted test entry reads the two offsets from the driver.
extern unsigned long strtoul(const char *, char **, int);

static uintptr_t expected_screen, expected_cells;
static struct tui_screen *display;
static struct tui_cell *frame;
static struct tui_cell saved[2000];
static unsigned char descriptor[sizeof *display];
static unsigned calls;
static int failure;

// Check the complete object representations, including the last cell and
// descriptor padding. Restore every byte before handing control to TUI.
static bool filled(const volatile unsigned char *p, size_t n, unsigned char value) {
    for (size_t i = 0; i < n; ++i)
        if (p[i] != value) return false;
    return true;
}

static bool writable(volatile unsigned char *p, size_t n) {
    for (size_t i = 0; i < n; ++i) p[i] = 0xa5;
    bool ok = filled(p, n, 0xa5);
    for (size_t i = 0; i < n; ++i) p[i] = 0;
    return ok && filled(p, n, 0);
}

static bool intact(void) {
    return !__builtin_memcmp(saved, frame, sizeof saved) &&
           !__builtin_memcmp(descriptor, display, sizeof descriptor);
}

static bool refuse(int reason) {
    if (!failure) failure = reason;
    return false;
}

bool __wrap_tui_init(struct tui_screen *s, int32_t columns, int32_t rows,
                     struct tui_cell *storage, size_t capacity) {
    ++calls;
    if (!s || !storage || columns != 80 || rows != 25 || capacity != 2000)
        return refuse(30);
    uintptr_t a = (uintptr_t)s, b = (uintptr_t)storage;
    if (a % alignof(struct tui_screen) || b % alignof(struct tui_cell))
        return refuse(31);
    if (a <= b ? b - a < sizeof *s : a - b < sizeof saved)
        return refuse(32);
    // Use the linked local symbols, never the first observed pointers, as
    // the authority for the two ranges. Check both before touching either.
    if (a != expected_screen || b != expected_cells) return refuse(33);
    if (calls == 1) {
        display = s;
        frame = storage;
        unsigned char *header = (unsigned char *)s;
        unsigned char *grid = (unsigned char *)storage;
        if (!filled(header, sizeof *s, 0)) return refuse(34);
        if (!filled(grid, sizeof saved, 0)) return refuse(35);
        if (!writable(header, sizeof *s) || !writable(grid, sizeof saved)) return refuse(39);
    } else if (!intact()) {
        return refuse(36);
    }
    bool ok = __real_tui_init(s, columns, rows, storage, capacity - (calls == 2));
    if (ok != (calls != 2)) return refuse(37);
    if (ok && (s->cells != storage || s->columns != 80 || s->rows != 25))
        return refuse(38);
    return ok;
}

int main(int argc, char **argv) {
    if (argc != 3) return 6;
    expected_screen = (uintptr_t)program_main + strtoul(argv[1], 0, 10);
    expected_cells = (uintptr_t)program_main + strtoul(argv[2], 0, 10);
    long first = program_main();
    if (failure) return failure;
    if (first != 0x250c || calls != 1) return 1;
    __builtin_memcpy(saved, frame, sizeof saved);
    __builtin_memcpy(descriptor, display, sizeof descriptor);
    if (program_main() != -1 || failure || calls != 2) return failure ? failure : 2;
    if (!intact()) return 3;
    if (program_main() != 0x250c || failure || calls != 3) return failure ? failure : 4;
    if (!display->cursor_visible || display->cursor_x != 7 || display->cursor_y != 2 ||
        __builtin_memcmp(saved, frame, sizeof saved)) return 5;
    return 0;
}
