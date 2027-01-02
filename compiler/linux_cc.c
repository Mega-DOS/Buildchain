// Linux entry for the production compiler's named and counted sources.
// Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <signal.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#define main counted_main
#include "../experiments/ld/bootstrap_host.c"
#undef main

#ifndef CC_HOSTED
#define CC_HOSTED
#endif
#ifndef CC_HOST_SPACE
#define CC_HOST_SPACE 1048576
#endif
#ifndef CC_HOST_OUTPUT
#define CC_HOST_OUTPUT 524288
#endif
#ifndef CC_HOST_LOG
#define CC_HOST_LOG 65536
#endif
#ifndef CC_HOST_FUNCTIONS
#define CC_HOST_FUNCTIONS 32
#endif
#ifndef CC_HOST_NODES
#define CC_HOST_NODES 1024
#endif
#ifndef CC_HOST_DEPTH
#define CC_HOST_DEPTH 24
#endif
#ifndef CC_HOST_OBJECTS
#define CC_HOST_OBJECTS 32
#endif
#ifndef CC_HOST_STORAGE
#define CC_HOST_STORAGE 786432
#endif
#define CC_NAMED_SOURCE
#include "cc.c"

// Match the shared file row layout and capacity selected by cc.c.
static_assert(sizeof files == FILE_ROWS * FILE_WORDS * sizeof files[0]);

static struct {
    char *path;
    dev_t device;
    ino_t inode;
} opened[FILE_ROWS];
static char **include_roots;
static unsigned root_count;
static const char *protected_output;
static const char *root_snapshot;
static const char *root_source;
static FILE *header_evidence;
static char *failed_source;
static unsigned failed_first;
static unsigned failed_count;
static const char *diagnostic_path;
static unsigned diagnostic_line;
#ifdef CC_HOSTED
static uint8_t host_diagnostics[LOG];
#else
static uint8_t host_diagnostics[4096];
#endif
static unsigned host_logged;
static size_t requested_log_room;

long host_write_log_byte(long byte) {
    if (byte < 0 || byte > 255 || !log_room || host_logged == sizeof host_diagnostics) return 1;
    log_room -= 1;
    host_diagnostics[host_logged] = (uint8_t)byte;
    host_logged += 1;
    return 0;
}

static bool write_diagnostic_part(const void *data, size_t count, size_t *room) {
    size_t writing = count < *room ? count : *room;
    bool complete = fwrite(data, 1, writing, stderr) == writing && writing == count;
    *room -= writing;
    return complete;
}

static int flush_diagnostics(int status) {
    size_t room = requested_log_room;
    bool complete = true;
    if (diagnostic_path) {
        char suffix[32];
        int count = snprintf(suffix, sizeof suffix, ":%u", diagnostic_line);
        if (count < 0 || (size_t)count >= sizeof suffix) return 2;
        complete = write_diagnostic_part(diagnostic_path, strlen(diagnostic_path), &room) && complete;
        complete = write_diagnostic_part(suffix, (size_t)count, &room) && complete;
    }
    complete = write_diagnostic_part(host_diagnostics, host_logged, &room) && complete;
    if (fflush(stderr)) complete = false;
    return complete ? status : 2;
}

struct evidence_identity {
    dev_t device;
    ino_t inode;
    bool created;
};
static struct evidence_identity capture_identity, snapshot_identity;

static FILE *create_evidence(const char *path, struct evidence_identity *identity) {
    int fd = open(path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0666);
    if (fd < 0) return nullptr;
    // A missing standard stream must still fail when the compiler writes.
    if (fd <= STDERR_FILENO) {
        int moved = fcntl(fd, F_DUPFD_CLOEXEC, STDERR_FILENO + 1);
        close(fd);
        if (moved < 0) return nullptr;
        fd = moved;
    }
    struct stat file;
    if (fstat(fd, &file)) {
        close(fd);
        return nullptr;
    }
    FILE *stream = fdopen(fd, "wb");
    if (!stream) {
        close(fd);
        return nullptr;
    }
    *identity = (struct evidence_identity){file.st_dev, file.st_ino, true};
    return stream;
}

static bool is_evidence(const struct stat *file, const struct evidence_identity *identity) {
    return identity->created && file->st_dev == identity->device && file->st_ino == identity->inode;
}

static void record_header(const char *path, const struct stat *file, unsigned count, unsigned mark) {
    if (!header_evidence) return;
    // A NUL ends the pathname. The byte count bounds the captured payload.
    if (fprintf(header_evidence, "%llu %llu %u %u %s", (unsigned long long)file->st_dev,
                (unsigned long long)file->st_ino, length, count, path) < 0 ||
        fputc(0, header_evidence) == EOF ||
        fwrite(workspace + length, 1, count, header_evidence) != count || fflush(header_evidence))
        fail(mark, "header evidence failed");
}

static void snapshot_root(unsigned count) {
    FILE *copy = create_evidence(root_snapshot, &snapshot_identity);
    if (!copy) {
        fail(0, "source snapshot failed");
        return;
    }
    bool complete = fwrite(workspace, 1, count, copy) == count;
    if (fclose(copy) || !complete) fail(0, "source snapshot failed");
}

static void remember_failed_source(const char *path, unsigned first, unsigned count) {
    free(failed_source);
    failed_source = strdup(path);
    failed_first = first;
    failed_count = count;
}

static bool append_source(int fd, const char *path, const struct stat *file, unsigned row, unsigned mark) {
    FILE *input = fdopen(fd, "rb");
    if (!input) {
        close(fd);
        fail(mark, "read failed");
        return false;
    }
    unsigned room = SPACE - length - used;
    unsigned count = (unsigned)fread(workspace + length, 1, room, input);
    bool extra = count == room && fgetc(input) != EOF;
    bool failed = ferror(input);
    if (fclose(input) || failed) fail(mark, "read failed");
    else if (extra) {
        if (!row) {
            remember_failed_source(path, length, count);
            fail(length + count, "workspace full");
        } else fail(mark, "workspace full");
    }
    else if (row) record_header(path, file, count, mark);
    else if (root_snapshot) snapshot_root(count);
    if (error) return false;
    for (unsigned i = 0; i < count; ++i) {
        unsigned byte = workspace[length + i];
        if (!source_byte(byte) || byte == 30) {
            remember_failed_source(path, length, count);
            fail(length + i, "invalid byte");
            return false;
        }
    }
    // The pending bytes occupy unused space until the complete read passes.
    files[row+FILE_FIRST] = length;
    length += count;
    files[row+FILE_END] = length;
    files[row+FILE_STATE] = 0;
    return true;
}

// A missing candidate permits the next search root. Other failures stop
// the search. Rows are sticky for the translation, including their bytes.
static int open_source(const char *path, unsigned mark, bool root) {
    int fd = open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0) {
        if (errno != ENOENT && errno != ENOTDIR) fail(mark, "read failed");
        return -1;
    }
    struct stat file, destination;
    if (fstat(fd, &file) || !S_ISREG(file.st_mode)) fail(mark, "read failed");
    else if (is_evidence(&file, &capture_identity) || is_evidence(&file, &snapshot_identity))
        fail(mark, "source aliases evidence");
    else if (protected_output && !stat(protected_output, &destination) &&
             file.st_dev == destination.st_dev && file.st_ino == destination.st_ino)
        fail(mark, "output aliases input source");
    if (error) {
        close(fd);
        return -1;
    }
    if (!root) {
        for (unsigned i = 0; i <= headers; ++i) {
            if (opened[i].device == file.st_dev && opened[i].inode == file.st_ino) {
                close(fd);
                unsigned row = i * FILE_WORDS;
                // Bytes and once/cycle state belong to the inode. A fresh
                // traversal uses the path selected by this include.
                if (row && !files[row+FILE_STATE] && strcmp(path, opened[i].path)) {
                    char *spelling = strdup(path);
                    if (!spelling) { fail(mark, "read failed"); return -1; }
                    free(opened[i].path);
                    opened[i].path = spelling;
                }
                return (int)row;
            }
        }
        if (headers == FILE_ROWS - 1) {
            close(fd);
            fail(mark, "header limit");
            return -1;
        }
    }
    unsigned i = root ? 0 : headers + 1;
    unsigned row = i * FILE_WORDS;
    char *name = strdup(path);
    if (!name) {
        close(fd);
        fail(mark, "read failed");
        return -1;
    }
    if (!append_source(fd, path, &file, row, mark)) {
        free(name);
        return -1;
    }
    opened[i].path = name;
    opened[i].device = file.st_dev;
    opened[i].inode = file.st_ino;
    if (!root) headers = i;
    return (int)row;
}

static int search_directory(const char *dir, size_t size, const char *name, unsigned mark) {
    char candidate[PATH_MAX];
    int count = snprintf(candidate, sizeof candidate, "%.*s%s%s", (int)size, dir,
                         size && dir[size - 1] != '/' ? "/" : "", name);
    if (count < 0 || (size_t)count >= sizeof candidate) {
        fail(mark, "header path limit");
        return -1;
    }
    return open_source(candidate, mark, false);
}

static unsigned source_header(unsigned at, unsigned size, unsigned mark) {
    if (!named_source()) return framed_header(at, size, mark);
    char name[64];
    if (size >= sizeof name) { fail(mark, "header name limit"); return 0; }
    memcpy(name, workspace + at, size);
    name[size] = '\0';
    int row = -1;
    if (workspace[at - 1] == '"') {
        const char *parent = opened[file_row / FILE_WORDS].path;
        const char *slash = strrchr(parent, '/');
        row = search_directory(parent, slash ? (size_t)(slash - parent + 1) : 0, name, mark);
    }
    for (unsigned i = 0; i < root_count && row < 0 && !error; ++i)
        row = search_directory(include_roots[i], strlen(include_roots[i]), name, mark);
    if (row < 0) fail(mark, "missing header");
    else if (!row) fail(mark, "recursive include");
    return error ? 0 : (unsigned)row;
}

static unsigned physical_line(unsigned first, unsigned end, unsigned at) {
    unsigned line = 1;
    unsigned i = first;
    if (at > end) at = end;
    while (i < at) {
        unsigned c = workspace[i];
        i += 1;
        if (c == 13) {
            if (i < at && workspace[i] == 10) i += 1;
            line += 1;
        } else if (c == 10) line += 1;
    }
    return line;
}

static void named_location(unsigned at) {
    const char *path = nullptr;
    unsigned first = 0;
    unsigned end = length;
    if (failed_source && at >= failed_first && at <= failed_first + failed_count) {
        path = failed_source;
        first = failed_first;
        end = failed_first + failed_count;
    } else {
        unsigned row = source_row(at);
        unsigned index = row / FILE_WORDS;
        if (index < FILE_ROWS && opened[index].path) {
            path = opened[index].path;
            first = (unsigned)files[row+FILE_FIRST];
            end = (unsigned)files[row+FILE_END];
        } else path = root_source;
    }
    if (!path) { framed_location(); return; }
    diagnostic_path = path;
    diagnostic_line = physical_line(first, end, at);
}

int main(int argc, char **argv) {
    // The compiler checks each write before reporting success. Let that
    // check see a full destination or closed pipe as soon as it writes.
    if (signal(SIGPIPE, SIG_IGN) == SIG_ERR ||
        setvbuf(stdout, nullptr, _IONBF, 0) || setvbuf(stderr, nullptr, _IONBF, 0)) return 2;
    requested_log_room = argc >= 3 ? strtoul(argv[2], nullptr, 10) : 0;
    int option = 3;
#ifdef CC_HOSTED
    if (argc > option && !strcmp(argv[option], "--preprocess")) {
        preprocessing_only = true;
        option += 1;
    }
#endif
    if (argc <= option || strcmp(argv[option], "--source"))
        return flush_diagnostics(counted_main(argc, argv));
    if (argc <= option + 1) return 2;
    root_source = argv[option+1];
    const char *header_capture = nullptr;
    include_roots = argv + option + 2;
    for (int i = option + 2; i < argc; i += 2) {
        if (i + 1 == argc) return 2;
        if (!strcmp(argv[i], "-I")) include_roots[root_count++] = argv[i+1];
        else if (!strcmp(argv[i], "--snapshot")) root_snapshot = argv[i+1];
        else if (!strcmp(argv[i], "--header-evidence")) header_capture = argv[i+1];
        else if (!strcmp(argv[i], "--protect-output")) protected_output = argv[i+1];
        else return 2;
    }
    output_room = strtoul(argv[1], nullptr, 10);
    log_room = strtoul(argv[2], nullptr, 10);
    files[0] = 1;
    if (header_capture) {
        header_evidence = create_evidence(header_capture, &capture_identity);
        if (!header_evidence) fail(0, "header evidence failed");
    }
    if (!error && open_source(argv[option+1], 0, true) < 0) fail(0, "missing source");
    int status = (int)stream_main();
    if (header_evidence && fclose(header_evidence)) status = 2;
    status = flush_diagnostics(status);
    for (unsigned i = 0; i < FILE_ROWS; ++i) free(opened[i].path);
    free(failed_source);
    return status;
}
