
static void text(const char *s, bool log) {
    unsigned i = 0;
    while (s[i]) {
        put(s[i], log);
        i += 1;
    }
}
static void emit(const char *s) { text(s, false); }
static void report(const char *s) { text(s, true); }

static void decimal(unsigned value, bool log) {
    unsigned n = 0;
    while (value || !n) {
        unsigned q = value / 10;
        digits[n] = '0' + value - q * 10;
        value = q;
        n += 1;
    }
    while (n) {
        n = n - 1;
        put(digits[n], log);
    }
}
