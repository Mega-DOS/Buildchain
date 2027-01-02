"""Build the exact production scanner slice with a small stream driver."""

from pathlib import Path


HERE = Path(__file__).resolve().parent
TOKENS = (HERE / "full" / "tokens.inc").read_bytes()


def function(name):
    marker = b"static "
    at = TOKENS.index(b" " + name + b"(")
    begin = TOKENS.rfind(marker, 0, at)
    brace = TOKENS.index(b"{", at)
    depth = 1
    end = brace + 1
    quoted = 0
    comment = 0
    while depth:
        byte = TOKENS[end]
        following = TOKENS[end + 1] if end + 1 < len(TOKENS) else 0
        if comment == 1:
            if byte == 10:
                comment = 0
        elif comment == 2:
            if byte == 42 and following == 47:
                comment = 0
                end += 1
        elif quoted:
            if byte == 92:
                end += 1
            elif byte == quoted:
                quoted = 0
        elif byte == 47 and following == 47:
            comment = 1
            end += 1
        elif byte == 47 and following == 42:
            comment = 2
            end += 1
        elif byte == 34 or byte == 39:
            quoted = byte
        elif byte == 123:
            depth += 1
        elif byte == 125:
            depth -= 1
        end += 1
    return TOKENS[begin:end] + b"\n"


STATE = TOKENS[:TOKENS.index(b"static unsigned peek")]
SCANNER = STATE + b"".join(function(name) for name in (
    b"peek", b"trivia", b"letter", b"digit", b"octal_digit", b"preprocessing_peek",
    b"preprocessing_number", b"preprocessing_literal", b"preprocessing_pair",
    b"preprocessing_punctuator", b"decimal_digits", b"hexadecimal", b"raw_next",
)) + b"static void next(void) { raw_next(); }\n" + function(b"word")

PRELUDE = b"""#pragma megados role program
typedef unsigned char uint8_t;
enum token_kind { END, NAME, NUMBER };
enum scalar_type { NONE, BOOL, CHAR, I8, U8, I16, U16, I32, U32, I64, U64 };
static uint8_t workspace[512];
static unsigned length;
static const char *error;
static unsigned bad;
static unsigned TOKEN_ARROW;
static unsigned TOKEN_LOGICAL_AND;
static unsigned TOKEN_LESS_EQUAL;
static unsigned TOKEN_EQUAL;
static unsigned TOKEN_GREATER_EQUAL;
static unsigned TOKEN_LOGICAL_OR;
static unsigned TOKEN_NOT_EQUAL;
static unsigned TOKEN_SHIFT_LEFT;
static unsigned TOKEN_SHIFT_RIGHT;
long read_byte(void);
long write_byte(long byte);
long write_log_byte(long byte);
static void fail(unsigned at, const char *why) {
    if (!error) { bad = at; error = why; }
}
"""

DRIVER = b"""
static void output_word(unsigned value) {
    if (write_byte(value & 255u)) return;
    if (write_byte((value >> 8u) & 255u)) return;
    if (write_byte((value >> 16u) & 255u)) return;
    if (write_byte((value >> 24u) & 255u)) return;
}
static void log_word(unsigned value) {
    if (write_log_byte(value & 255u)) return;
    if (write_log_byte((value >> 8u) & 255u)) return;
    if (write_log_byte((value >> 16u) & 255u)) return;
    if (write_log_byte((value >> 24u) & 255u)) return;
}
static void log_text(const char *text) {
    unsigned i = 0;
    while (text[i]) { if (write_log_byte(text[i])) return; i += 1; }
    if (write_log_byte(0)) return;
}
static void reset_scanner(void) {
    TOKEN_ARROW = 128; TOKEN_SHIFT_LEFT = 129; TOKEN_SHIFT_RIGHT = 130;
    TOKEN_NOT_EQUAL = 161; TOKEN_LOGICAL_AND = 166; TOKEN_LESS_EQUAL = 188;
    TOKEN_EQUAL = 189; TOKEN_GREATER_EQUAL = 190; TOKEN_LOGICAL_OR = 252;
    file_begin = 0; limit = length; line_head = 0; pos = 0; start = 0;
    token = END; number = 0; number_type = NONE; preprocessing_only = 0;
    error = 0; bad = 0;
}
static void scan_one(unsigned count) {
    length = 0; error = 0; bad = 0;
    while (length < count && !error) {
        long c = read_byte();
        if (c < 0) { error = "short frame"; bad = length; }
        if (!error) { workspace[length] = c; length += 1; }
    }
    if (!error) { reset_scanner(); next(); }
    while (!error) {
        output_word(token); output_word(start); output_word(pos);
        output_word(token == NUMBER ? number : 0);
        output_word(token == NUMBER ? number_type : NONE);
        output_word(line_head);
        if (token == END) return;
        next();
    }
    log_word(bad); log_text(error);
}
long stream_main(void) {
    long count = read_byte();
    while (-1 < count) { scan_one(count); count = read_byte(); }
    return 0;
}
"""

SOURCE = PRELUDE + SCANNER + DRIVER
