
// Byte offsets refer to the unmodified input, including CR and LF.
// Restrict lookahead (including comments) to one physical file.
static unsigned file_begin;
static unsigned limit;
static unsigned line_head;
static unsigned pos;
static unsigned start;
static unsigned token;
static unsigned number;
static unsigned number_type;
#ifdef CC_HOSTED
static unsigned preprocessing_only;
#endif

static unsigned peek(void) { return pos < limit ? workspace[pos] : 0; }

static void trivia(void) {
    line_head = pos == file_begin;
    bool more = true;
    while (more && !error) {
        while (peek() == ' ' || (peek() >= 9 && peek() <= 13)) {
            if (peek() == 10 || peek() == 13) line_head = 1;
            pos += 1;
        }
        more = false;
        if (peek() == '/' && pos + 1 < limit) {
            unsigned c = workspace[pos+1];
            if (c == '/') {
                pos += 2;
                while (pos < limit && peek() != 10 && peek() != 13) { pos += 1; }
                more = true;
            } else if (c == '*') {
                unsigned begin = pos;
                pos += 2;
                while (pos + 1 < limit && !(peek() == '*' && workspace[pos+1] == '/')) {
                    pos += 1;
                }
                if (pos + 1 >= limit) fail(begin, "unterminated comment");
                else pos += 2;
                more = true;
            }
        }
    }
}

static bool letter(unsigned c) {
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_';
}
static bool digit(unsigned c) { return c >= '0' && c <= '9'; }

#ifdef CC_HOSTED
static void preprocessing_number(void) {
    bool exponent = false;
    while (pos < limit) {
        unsigned c = peek();
        if (letter(c) || digit(c) || c == '.') {
            exponent = c == 'e' || c == 'E' || c == 'p' || c == 'P';
            pos += 1;
        } else if (exponent && (c == '+' || c == '-')) {
            exponent = false;
            pos += 1;
        } else return;
    }
}

static void preprocessing_quote(unsigned quote) {
    token = 129;
    pos += 1;
    while (pos < limit && peek() != quote && peek() != 10 && peek() != 13) {
        if (peek() == 92 && pos + 1 < limit) pos += 1;
        pos += 1;
    }
    if (pos == limit || peek() != quote) fail(start, "unterminated literal");
    else pos += 1;
}
#endif

static void decimal_digits(void) {
    while (digit(peek()) && !error) {
        unsigned d = peek() - '0';
        if (number > (4294967295u - d) / 10) fail(start, "literal overflow");
        else number = number * 10 + d;
        pos += 1;
    }
    number_type = number > 2147483647 ? I64 : I32;
}

static void hexadecimal(void) {
    pos += 2;
    bool more = true;
    while (pos < limit && more && !error) {
        unsigned c = peek();
        if (digit(c)) c = c - '0';
        else if (c >= 'a' && c <= 'f') c = c - 'a' + 10;
        else if (c >= 'A' && c <= 'F') c = c - 'A' + 10;
        else { more = false; continue; }
        if (number > 268435455) fail(start, "literal overflow");
        else number = number * 16 + c;
        pos += 1;
    }
    if (pos == start + 2) fail(start, "expected hex digit");
    // A sign immediately after E belongs to the same preprocessing number.
    if ((peek() == '+' || peek() == '-') &&
        (workspace[pos-1] == 'e' || workspace[pos-1] == 'E'))
        fail(start, "invalid integer suffix");
    number_type = number > 2147483647 ? U32 : I32;
}

// The preprocessor owns next(). This scanner returns one physical token
// without interpreting directives or replacing object-like macros.
static void raw_next(void) {
    token = END;
    if (error) return;
    trivia();
    if (error) return;
    start = pos;
    if (pos == limit) return;
    unsigned c = peek();
#ifdef CC_HOSTED
    if (preprocessing_only && (c == '"' || c == 39)) {
        preprocessing_quote(c);
    } else
#endif
    if (letter(c)) {
        token = NAME;
        while (letter(peek()) || digit(peek())) { pos += 1; }
#ifdef CC_HOSTED
        if (!preprocessing_only && pos - start > 31) fail(start, "identifier limit");
#else
        if (pos - start > 31) fail(start, "identifier limit");
#endif
    } else if (digit(c)) {
        token = NUMBER;
        number = 0;
#ifdef CC_HOSTED
        if (preprocessing_only) preprocessing_number();
        else if (c == '0' && pos + 1 < limit && digit(workspace[pos+1])) {
#else
        if (c == '0' && pos + 1 < limit && digit(workspace[pos+1])) {
#endif
            fail(start, "octal literal unsupported");
        } else if (c == '0' && pos + 1 < limit &&
            (workspace[pos+1] == 'x' || workspace[pos+1] == 'X')) hexadecimal();
        else decimal_digits();
#ifdef CC_HOSTED
        if (!preprocessing_only && (peek() == 'u' || peek() == 'U')) {
#else
        if (peek() == 'u' || peek() == 'U') {
#endif
            pos += 1;
            number_type = U32;
        }
#ifdef CC_HOSTED
        if (!preprocessing_only && (letter(peek()) || digit(peek())))
#else
        if (letter(peek()) || digit(peek()))
#endif
            fail(start, "invalid integer suffix");
    } else if (c >= 33 && c <= 126) {
        token = c;
        pos += 1;
#ifdef CC_HOSTED
        if (preprocessing_only) {
            bool more = true;
            while (pos < limit && more) {
                unsigned next = peek();
                more = next >= 33 && next <= 126 && !letter(next) && !digit(next) &&
                       next != '"' && next != 39;
                if (more && next == '/' && pos + 1 < limit &&
                    (workspace[pos+1] == '/' || workspace[pos+1] == '*')) more = false;
                if (more) pos += 1;
            }
            if (pos - start > 1) token = 129;
        }
        // A distinct token outside the input alphabet. Whitespace
        // between '-' and '>' must never form an arrow.
        else if (c == '-' && peek() == '>') {
#else
        if (c == '-' && peek() == '>') {
#endif
            token = 128;
            pos += 1;
        }
        else if ((c == '-' || c == '+') && c == peek()) fail(start, "unsupported operator");
    } else fail(start, "invalid byte");
}

static void next(void);

static bool word(const char *s) {
    if (token != NAME) return false;
    unsigned i = 0;
    while (s[i] && i < pos - start && workspace[start+i] == s[i]) { i += 1; }
    return !s[i] && i == pos - start;
}
static void need(unsigned kind) {
    if (token != kind) fail(start, "unexpected token");
    else next();
}
static void keyword(const char *s) {
    if (!word(s)) fail(start, "expected keyword");
    else next();
}

static bool take(unsigned kind) {
    if (token != kind) return false;
    next();
    return true;
}
static bool accept(const char *s) {
    if (!word(s)) return false;
    next();
    return true;
}
