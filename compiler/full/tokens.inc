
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
                    if (peek() == 10 || peek() == 13) line_head = 1;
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

static void next(void) {
    token = END;
    if (error) return;
    trivia();
    if (error) return;
    start = pos;
    if (pos == limit) return;
    unsigned c = peek();
    if (c == 39) {
        if (pos + 2 >= limit || workspace[pos+2] != 39 || workspace[pos+1] < 32 ||
            workspace[pos+1] > 126 || workspace[pos+1] == 39 || workspace[pos+1] == 92) {
            fail(start, "malformed character literal");
        } else {
            token = NUMBER;
            number = workspace[pos+1];
            number_type = I32;
            pos += 3;
        }
    } else if (c == 34) {
        token = 34;
        pos += 1;
        while (pos < limit && workspace[pos] != 34 && !error) {
            c = workspace[pos];
            if (c < 32 || c == 127) fail(start, "invalid string byte");
            else if (c == 92) {
                pos += 1;
                if (pos == limit) fail(start, "unterminated string literal");
                else {
                    c = workspace[pos];
                    if (c != 34 && c != 92 && c != 'n' && c != 'r' &&
                        c != 't' && c != '0') fail(pos, "unsupported string escape");
                }
            }
            pos += 1;
        }
        if (!error && pos == limit) fail(start, "unterminated string literal");
        else if (!error) pos += 1;
    } else if (letter(c)) {
        token = NAME;
        while (letter(peek()) || digit(peek())) { pos += 1; }
        if (pos - start > 31) fail(start, "identifier limit");
    } else if (digit(c)) {
        token = NUMBER;
        number = 0;
        if (c == '0' && pos + 1 < limit && digit(workspace[pos+1])) {
            fail(start, "octal literal unsupported");
        }
        if (c == '0' && pos + 1 < limit &&
            (workspace[pos+1] == 'x' || workspace[pos+1] == 'X')) hexadecimal();
        else decimal_digits();
        if (peek() == 'u' || peek() == 'U') {
            pos += 1;
            number_type = U32;
        }
        if (letter(peek()) || digit(peek())) fail(start, "invalid integer suffix");
    } else if (c >= 33 && c <= 126) {
        token = c;
        pos += 1;
        // A distinct token outside the input alphabet. Whitespace
        // between '-' and '>' must never form an arrow.
        if (c == '-' && peek() == '>') {
            token = TOKEN_ARROW;
            pos += 1;
        }
        else if (c == '<' && peek() == '=') { token = TOKEN_LESS_EQUAL; pos += 1; }
        else if (c == '>' && peek() == '=') { token = TOKEN_GREATER_EQUAL; pos += 1; }
        else if (c == '=' && peek() == '=') { token = TOKEN_EQUAL; pos += 1; }
        else if (c == '!' && peek() == '=') { token = TOKEN_NOT_EQUAL; pos += 1; }
        else if (c == '&' && peek() == '&') { token = TOKEN_LOGICAL_AND; pos += 1; }
        else if (c == '|' && peek() == '|') { token = TOKEN_LOGICAL_OR; pos += 1; }
        else if (c == '<' && peek() == '<') { token = TOKEN_SHIFT_LEFT; pos += 1; }
        else if (c == '>' && peek() == '>') { token = TOKEN_SHIFT_RIGHT; pos += 1; }
        else if (c == '+' && peek() == '=') {
            token = c + 128;
            pos += 1;
        }
        else if ((c == '-' || c == '+') && c == peek()) fail(start, "unsupported operator");
    } else fail(start, "invalid byte");
}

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
