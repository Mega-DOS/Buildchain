/* Linux entry for production CC output.
 * Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <limits.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

#ifdef COUNTED_STREAMS
#define ENTRY stream_main

static long have_stream(int fd, int direction) {
    int flags = fcntl(fd, F_GETFL);
    if (flags < 0 || (flags & O_PATH)) return 0;
    int access = flags & O_ACCMODE;
    return access == direction || access == O_RDWR;
}

long have_input(void) { return have_stream(STDIN_FILENO, O_RDONLY); }
long have_output(void) { return have_stream(STDOUT_FILENO, O_WRONLY); }
long have_log(void) { return have_stream(STDERR_FILENO, O_WRONLY); }

long read_byte(void) {
    unsigned char byte;
    ssize_t count;
    do {
        count = read(STDIN_FILENO, &byte, 1);
    } while (count < 0 && errno == EINTR);
    if (count == 1) return byte;
    return count == 0 ? -1 : -2;
}

static long write_one(int fd, long value) {
    if (value < 0 || value > 255) return 1;
    unsigned char byte = (unsigned char)value;
    ssize_t count;
    do {
        count = write(fd, &byte, 1);
    } while (count < 0 && errno == EINTR);
    if (count == 1) return 0;
    return count == 0 || errno == ENOSPC ? 2 : 1;
}

long write_byte(long value) { return write_one(STDOUT_FILENO, value); }
long write_log_byte(long value) { return write_one(STDERR_FILENO, value); }
#else
#define ENTRY program_main
#endif

long ENTRY(void);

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
#ifdef COUNTED_STREAMS
    // Deliver a closed output pipe as a counted write error to stream_main.
    if (signal(SIGPIPE, SIG_IGN) == SIG_ERR) return 2;
#endif
    uint64_t result = (uint64_t)ENTRY();
    return dprintf((int)fd, "%016" PRIx64 "\n", result) == 17 ? 0 : 2;
}
