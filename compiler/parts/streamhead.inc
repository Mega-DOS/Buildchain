
long have_input(void);
long have_output(void);
long have_log(void);
long read_byte(void);
long write_byte(long byte);
long write_log_byte(long byte);

static void fail(unsigned at, const char *why) {
    if (!error) {
        bad = at;
        error = why;
    }
}

// Check before adding, even if the sum would wrap an unsigned index.
static bool fits(unsigned prefix, unsigned count) {
    return prefix <= SPACE && count <= SPACE - prefix;
}

static bool source_byte(long c) {
    return c > 0 && c <= 126 && (c >= 32 || c == 30 || (c >= 9 && c <= 13));
}

static unsigned find_header(unsigned at, unsigned size);

// The counted compiler opens only headers supplied in its framed input.
// CC_NAMED_SOURCE renames this default while the host adapter binds files.
static unsigned source_header(unsigned at, unsigned size, unsigned mark) {
    unsigned row = find_header(at, size);
    if (!row) fail(mark, "missing header");
    return row;
}

static unsigned assembly_byte(unsigned i) { return workspace[SPACE - 1 - i]; }
