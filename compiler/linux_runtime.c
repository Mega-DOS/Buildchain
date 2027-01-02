/* Linux entry for production CC output.
 * Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
 */
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <inttypes.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>

long program_main(void);

int main(int argc, char **argv) {
    if (argc != 2) {
        fprintf(stderr, "usage: %s RESULT_FD\n", argv[0]);
        return 2;
    }
    char *end;
    errno = 0;
    long fd = strtol(argv[1], &end, 10);
    if (errno || *end || fd < 3 || fd > INT_MAX) {
        fputs("expected a result file descriptor >= 3\n", stderr);
        return 2;
    }
    uint64_t result = (uint64_t)program_main();
    return dprintf((int)fd, "%016" PRIx64 "\n", result) == 17 ? 0 : 2;
}
