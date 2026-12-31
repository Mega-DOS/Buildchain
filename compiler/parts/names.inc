
// A name is a span in the original input. Only function signatures survive
// the closing brace. A definition can reuse a prototype's earlier slot,
// so keep the signature count separate from the function being parsed.
static uint64_t names[FUNCTIONS];
static uint64_t results[FUNCTIONS];
static uint64_t params[FUNCTIONS];
static uint64_t linkage[FUNCTIONS];
static unsigned signatures;
static unsigned current;
static unsigned formal;
static unsigned exports;
static unsigned expression_type;

static bool reserved(void) {
    static const uint8_t words[] =
        "alignas alignof auto bool break case char const constexpr continue default do double "
        "else enum extern false float for goto if inline int long nullptr register restrict "
        "return short signed sizeof static static_assert struct switch thread_local true typedef "
        "typeof typeof_unqual union unsigned void volatile while _Alignas _Alignof _Atomic "
        "_BitInt _Bool _Complex _Decimal32 _Decimal64 _Decimal128 _Generic _Imaginary "
        "_Noreturn _Static_assert _Thread_local ";
    unsigned begin = 0;
    while (begin < sizeof words - 1) {
        unsigned end = begin;
        while (words[end] != ' ') { end += 1; }
        unsigned n = end - begin;
        if (n == pos - start) {
            unsigned i = 0;
            while (i < n && source[start+i] == words[begin+i]) { i += 1; }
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
    unsigned i = at;
    while (i < length && (letter(source[i]) || digit(source[i]))) { i += 1; }
    return i - at;
}
static bool same(unsigned a, unsigned b) {
    unsigned n = span(a);
    if (n != span(b)) return false;
    for (unsigned i = 0; i < n; ++i) {
        if (source[a+i] != source[b+i]) return false;
    }
    return true;
}
static unsigned lookup(unsigned at) {
    for (unsigned i = 1; i <= signatures; ++i) {
        if (same(names[i], at)) return i;
    }
    return 0;
}
