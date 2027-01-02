// compiler/parts | Native C23 compiler, one stream per translation.
// One file keeps the Stage 0 build independent of host preprocessing.
// See compiler/README.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
typedef unsigned char uint8_t;
typedef unsigned long uint64_t;

enum { SPACE = 40960, OUTPUT = 32768, NODES = 128, FUNCTIONS = 32, DEPTH = 24 };
enum { END, NAME, NUMBER };
enum { NONE, BOOL, CHAR, I8, U8, I16, U16, I32, U32, I64, U64 };
enum { DEFINED, DECLARED, IMPORTED, EXPORTED };
enum { LITERAL, CONVERT, PARAM, CALL, NEGATE, SELECT, LOCAL, GUARD, LOOP };

// Lexical compound tokens and typed IR operations occupy separate ranges.
// The reviewed Stage 0 has a fixed 32-enumerator budget, already consumed by
// the public limits and IR types above. These named opcode objects are set once
// at entry and never mutated while a translation is live.
static unsigned TOKEN_ARROW;
static unsigned TOKEN_LOGICAL_AND;
static unsigned TOKEN_LESS_EQUAL;
static unsigned TOKEN_EQUAL;
static unsigned TOKEN_GREATER_EQUAL;
static unsigned TOKEN_LOGICAL_OR;
static unsigned TOKEN_SHIFT_LEFT;
static unsigned TOKEN_SHIFT_RIGHT;
static unsigned OP_LESS;
static unsigned OP_LESS_EQUAL;
static unsigned OP_GREATER;
static unsigned OP_GREATER_EQUAL;
static unsigned OP_EQUAL;
static unsigned OP_LOGICAL_AND;
static unsigned OP_LOGICAL_OR;
static unsigned OP_SHIFT_LEFT;
static unsigned OP_SHIFT_RIGHT;
static unsigned OP_BIT_AND;

// Stage 0 supports one initialized record table and one zero-filled
// table of unsigned fields. Each has one owner here. All storage is
// static, with one active stream and one active function at a time.
struct translation {
    char request[29];
    unsigned signatures, exports, labels, peak;
};
static struct translation unit[] = {{.request = "#pragma megados role program", 0}};
struct function_ir {
    unsigned symbol, parameters, count, expression_type, root;
    unsigned locals, slots;
};
static struct function_ir body[1];

static void initialize_opcodes(void) {
    unsigned code = 128;
    TOKEN_ARROW = code;
    TOKEN_LOGICAL_AND = 166;
    TOKEN_LESS_EQUAL = 188;
    TOKEN_EQUAL = 189;
    TOKEN_GREATER_EQUAL = 190;
    TOKEN_LOGICAL_OR = 252;
    OP_LESS = 16;
    OP_LESS_EQUAL = 17;
    OP_GREATER = 18;
    OP_GREATER_EQUAL = 19;
    OP_EQUAL = 20;
    OP_LOGICAL_AND = 21;
    OP_LOGICAL_OR = 22;
    TOKEN_SHIFT_LEFT = 129;
    TOKEN_SHIFT_RIGHT = 130;
    OP_SHIFT_LEFT = 23;
    OP_SHIFT_RIGHT = 24;
    OP_BIT_AND = 25;
}

// Once input ends, stage assembly immediately after its last byte.
// Offsets into the original source remain valid through translation.
static uint8_t workspace[SPACE];
static uint8_t digits[10];
static unsigned length;
static unsigned used;
static uint8_t diagnostics[4096];
static unsigned logged;
static const char *error;
static unsigned bad;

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

static void put(unsigned c, bool log) {
    if (log) {
        if (logged == 4096) fail(length, "evidence limit");
        else {
            diagnostics[logged] = c;
            logged += 1;
        }
    } else if (!error) {
        if (used >= OUTPUT) fail(length, "assembly limit");
        else if (!fits(length, used + 1)) fail(length, "workspace full");
        else {
            workspace[length+used] = c;
            used += 1;
        }
    }
}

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
