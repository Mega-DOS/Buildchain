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
static unsigned TOKEN_NOT_EQUAL;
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
static unsigned OP_IF;
static unsigned OP_ELSE;
static unsigned OP_END;
static unsigned OP_CONTINUE;
static unsigned OP_RETURN;
static unsigned OP_NOT_EQUAL;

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
static uint8_t scope_base[16];
static uint8_t scope_slots[16];
static unsigned scope_depth;
static unsigned control_depth;
static unsigned active_slots;
// Full-profile declarations retain source linkage until the translation has
// seen every definition. Native AS accepts calls to later local labels.
static uint8_t internal_linkage[FUNCTIONS];
static uint8_t referenced[FUNCTIONS];

static void initialize_opcodes(void) {
    unsigned code = 128;
    TOKEN_ARROW = code;
    TOKEN_LOGICAL_AND = 166;
    TOKEN_LESS_EQUAL = 188;
    TOKEN_EQUAL = 189;
    TOKEN_GREATER_EQUAL = 190;
    TOKEN_LOGICAL_OR = 252;
    TOKEN_NOT_EQUAL = 161;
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
    OP_IF = 26;
    OP_ELSE = 27;
    OP_END = 28;
    OP_CONTINUE = 29;
    OP_RETURN = 30;
    OP_NOT_EQUAL = 31;
}

// Source grows upward and assembly grows downward. Appending a named file
// leaves both existing source offsets and staged assembly in place.
static uint8_t workspace[SPACE];
static uint8_t digits[10];
static unsigned length;
static unsigned used;
#ifndef CC_HOSTED
static uint8_t diagnostics[4096];
#endif
static unsigned logged;
static const char *error;
static unsigned bad;
