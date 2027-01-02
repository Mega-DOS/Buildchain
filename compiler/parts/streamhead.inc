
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
