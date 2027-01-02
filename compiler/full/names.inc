
// The front end compares spans in the original input. Each signature
// also owns its counted spelling so emission needs no lexer or source.
static uint64_t names[FUNCTIONS];
static uint8_t spellings[FUNCTIONS * 32];
static uint64_t results[FUNCTIONS];
static uint64_t params[FUNCTIONS];
static uint64_t linkage[FUNCTIONS];

static bool reserved(void) {
    static const uint8_t words[] =
        "alignas alignof auto bool break case char const constexpr continue default do double "
        "else enum extern false float for goto if inline int long nullptr register restrict "
        "return short signed sizeof static static_assert struct switch thread_local true typedef "
        "typeof typeof_unqual union unsigned void volatile while _Alignas _Alignof _Atomic "
        "_BitInt _Bool _Complex _Decimal32 _Decimal64 _Decimal128 _Generic _Imaginary "
        "_Noreturn _Static_assert _Thread_local __builtin_offsetof ";
    unsigned begin = 0;
    while (begin < sizeof words - 1) {
        unsigned end = begin;
        while (words[end] != ' ') { end += 1; }
        unsigned n = end - begin;
        if (n == pos - start) {
            unsigned i = 0;
            while (i < n && workspace[start+i] == words[begin+i]) { i += 1; }
            if (i == n) return true;
        }
        begin = end + 1;
    }
    return false;
}
static unsigned name(void) {
    unsigned at = start;
    if (token != NAME || reserved()) fail(at, "expected identifier");
    else next();
    return at;
}
static unsigned span(unsigned at) {
    unsigned end = length;
    // Named files are appended in row order and can have no separator.
    if (at < end && files[0]) {
        unsigned row = 0;
        while (at >= files[row+2]) { row += FILE_WORDS; }
        end = files[row+2];
    }
    unsigned i = at;
    while (i < end && (letter(workspace[i]) || digit(workspace[i]))) { i += 1; }
    return i - at;
}
static bool same(unsigned a, unsigned b) {
    unsigned n = span(a);
    if (n != span(b)) return false;
    for (unsigned i = 0; i < n; ++i) {
        if (workspace[a+i] != workspace[b+i]) return false;
    }
    return true;
}
static unsigned lookup(unsigned at) {
    for (unsigned i = 1; i <= unit[0].signatures; ++i) {
        if (same(names[i], at)) return i;
    }
    return 0;
}
static void bind_name(unsigned index, unsigned at) {
    names[index] = at;
    unsigned n = span(at);
    spellings[index*32] = n;
    for (unsigned i = 0; i < n; ++i) spellings[index*32+1+i] = workspace[at+i];
}
