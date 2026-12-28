// Host fixture for the same launch record, counted transfers and short writes.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include "streams.h"

enum { INPUT = 21, OUTPUT = 45, LOG = 23 };
static size_t room, log_room;

struct transfer raw(uint64_t op, uint32_t handle, uint64_t bytes, uint64_t count) {
    assert(count > 0 && count <= 8);
    unsigned n = 0;
    if (op == RAW_READ) {
        assert(handle == INPUT && !bytes);
        // Deliberately split even full packets into smaller reads.
        while (n < count && n < 5) {
            int c = getchar();
            if (c == EOF) break;
            bytes |= (uint64_t)c << (8 * n++);
        }
        assert(!ferror(stdin));
        return (struct transfer){n ? OK : END, n, bytes};
    }
    assert(op == RAW_WRITE && (handle == OUTPUT || handle == LOG));
    size_t *left = handle == LOG ? &log_room : &room;
    while (n < count && *left) {
        int c = fputc((uint8_t)(bytes >> (8 * n)), handle == LOG ? stderr : stdout);
        assert(c != EOF);
        --*left;
        ++n;
    }
    return (struct transfer){n == count ? OK : FULL, n, 0};
}

uint64_t program_main(const struct launch *, size_t);

int main(int argc, char **argv) {
    assert(argc == 3);
    room = strtoul(argv[1], nullptr, 10);
    log_room = strtoul(argv[2], nullptr, 10);
    size_t length = sizeof(struct launch) + 3 * sizeof(struct grant);
    struct launch *record = calloc(1, length);
    assert(record);
    record->magic = 0x504c444d;
    record->version = 1;
    record->header = sizeof *record;
    record->length = length;
    record->grants = 3;
    record->stream[0] = (struct grant){3, LOG, 2, 0x00080100};
    record->stream[1] = (struct grant){1, INPUT, 1, 0x00010100};
    record->stream[2] = (struct grant){2, OUTPUT, 2, 0x00080100};
    int result = (int)program_main(record, length);
    free(record);
    return result;
}
