// Linux entry for the production compiler's named and counted sources.
// Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#define main counted_main
#include "../experiments/ld/bootstrap_host.c"
#undef main

#define CC_NAMED_SOURCE
#include "cc.c"

static struct {
    char *path;
    dev_t device;
    ino_t inode;
} opened[9];
static char **include_roots;
static unsigned root_count;
static const char *protected_output;
static const char *root_snapshot;

static void snapshot_root(unsigned count) {
    FILE *copy = fopen(root_snapshot, "wbx");
    if (!copy) {
        fail(0, "source snapshot failed");
        return;
    }
    bool complete = fwrite(workspace, 1, count, copy) == count;
    if (fclose(copy) || !complete) fail(0, "source snapshot failed");
}

static bool append_source(int fd, unsigned row, unsigned mark) {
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
    else if (extra) fail(mark, "workspace full");
    else if (!row && root_snapshot) snapshot_root(count);
    if (error) return false;
    for (unsigned i = 0; i < count; ++i) {
        unsigned byte = workspace[length + i];
        if (!source_byte(byte) || byte == 30) {
            fail(length + i, "invalid byte");
            return false;
        }
    }
    // The pending bytes occupy unused space until the complete read passes.
    files[row+1] = length;
    length += count;
    files[row+2] = length;
    files[row+3] = 0;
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
                return (int)(i * 6);
            }
        }
        if (headers == 8) {
            close(fd);
            fail(mark, "header limit");
            return -1;
        }
    }
    unsigned i = root ? 0 : headers + 1;
    unsigned row = i * 6;
    char *name = strdup(path);
    if (!name) {
        close(fd);
        fail(mark, "read failed");
        return -1;
    }
    if (!append_source(fd, row, mark)) {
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
    memcpy(name, workspace + at, size);
    name[size] = '\0';
    int row = -1;
    if (workspace[at - 1] == '"') {
        const char *parent = opened[file_row / 6].path;
        const char *slash = strrchr(parent, '/');
        row = search_directory(parent, slash ? (size_t)(slash - parent + 1) : 0, name, mark);
    }
    for (unsigned i = 0; i < root_count && row < 0 && !error; ++i)
        row = search_directory(include_roots[i], strlen(include_roots[i]), name, mark);
    if (row < 0) fail(mark, "missing header");
    else if (!row) fail(mark, "recursive include");
    return error ? 0 : (unsigned)row;
}

int main(int argc, char **argv) {
    if (argc < 4 || strcmp(argv[3], "--source")) return counted_main(argc, argv);
    if (argc < 5) return 2;
    include_roots = argv + 5;
    for (int i = 5; i < argc; i += 2) {
        if (i + 1 == argc) return 2;
        if (!strcmp(argv[i], "-I")) include_roots[root_count++] = argv[i+1];
        else if (!strcmp(argv[i], "--snapshot")) root_snapshot = argv[i+1];
        else if (!strcmp(argv[i], "--protect-output")) protected_output = argv[i+1];
        else return 2;
    }
    output_room = strtoul(argv[1], nullptr, 10);
    log_room = strtoul(argv[2], nullptr, 10);
    files[0] = 1;
    if (open_source(argv[4], 0, true) < 0) fail(0, "missing source");
    int status = (int)stream_main();
    for (unsigned i = 0; i < sizeof opened / sizeof opened[0]; ++i) free(opened[i].path);
    return status;
}
