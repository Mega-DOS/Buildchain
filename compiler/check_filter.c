// Independent host streams for the two C inputs. See filter.md.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
#include <stdio.h>
#include <stdlib.h>

long stream_main(void);
static long reads, writes, capacity, error_at;

long have_input(void) { return 11; }
long have_output(void) { return 12; }

long read_byte(void) {
    if (reads++ == error_at) return -2;
    int c = getchar();
    return c != EOF ? c : ferror(stdin) ? -2 : -1;
}

long write_byte(long byte) {
    if (byte < 0 || byte > 255) return 1;
    if (writes++ == capacity) return 2;
    return putchar((int)byte) == EOF;
}

int main(int argc, char **argv) {
    if (argc != 3) return 3;
    capacity = atol(argv[1]);
    error_at = atol(argv[2]);
    long result = stream_main();
    fprintf(stderr, "%ld %ld\n", reads, writes);
    return (int)result;
}
