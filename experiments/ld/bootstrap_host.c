// Native stdio harness for bootstrap.c. This is reference-only; the guest
// proof uses the stream runtime emitted by CC and no prebuilt helper object.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>

static size_t output_room;
static size_t log_room;
static size_t read_count;
static size_t fail_read_at = (size_t)-1;
static unsigned missing_role;

long have_input(void) { return missing_role == 1 ? 0 : 21; }
long have_output(void) { return missing_role == 2 ? 0 : 45; }
long have_log(void) { return missing_role == 3 ? 0 : 23; }

long read_byte(void) {
    if (read_count == fail_read_at) return -2;
    int byte = fgetc(stdin);
    if (byte != EOF) {
        ++read_count;
        return byte;
    }
    return ferror(stdin) ? -2 : -1;
}

static long write_one(FILE *stream, size_t *room, long byte) {
    if (byte < 0 || byte > 255) return 1;
    if (!*room) return 2;
    if (fputc((unsigned char)byte, stream) == EOF) return 1;
    --*room;
    return 0;
}

long write_byte(long byte) { return write_one(stdout, &output_room, byte); }
long write_log_byte(long byte) { return write_one(stderr, &log_room, byte); }

long stream_main(void);

int main(int argc, char **argv) {
    assert(argc >= 3 && argc <= 5);
    output_room = strtoul(argv[1], nullptr, 10);
    log_room = strtoul(argv[2], nullptr, 10);
    if (argc >= 4) fail_read_at = strtoul(argv[3], nullptr, 10);
    if (argc == 5) missing_role = (unsigned)strtoul(argv[4], nullptr, 10);
    return (int)stream_main();
}
