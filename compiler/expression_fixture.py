"""Build the exact production expression parser with a bounded stream driver.

Function boundaries use the next production declaration, not brace counting;
character literals and comments therefore cannot truncate an extracted body.
The named extracted components remain byte-exact. ``ADAPTER`` supplies only
the smaller fixture namespace and evaluator around those production bytes.
"""

from pathlib import Path
import re

try:
    from .scanner_fixture import SCANNER
except ImportError:
    from scanner_fixture import SCANNER


HERE = Path(__file__).resolve().parent


def part(name):
    return (HERE / name).read_bytes()


def function(source, name):
    declaration = re.compile(rb"(?m)^static [^\n;{]+\b" + name + rb"\([^;\n]*\) \{")
    match = declaration.search(source)
    if not match:
        raise ValueError(f"missing production function {name.decode()}")
    following = re.search(rb"(?m)^static [^\n;{]+\b[a-z_][a-z0-9_]*\([^;\n]*\) \{",
                          source[match.end():])
    end = len(source) if following is None else match.end() + following.start()
    return source[match.start():end].rstrip() + b"\n\n"


PARSER_FILE = part("full/parser.inc")
PARSER = PARSER_FILE[:PARSER_FILE.index(b"\nstatic void function")]
TOKENS_FILE = part("full/tokens.inc")
TOKENS = SCANNER + TOKENS_FILE[TOKENS_FILE.index(b"static void need") :]
INTEGERS_FILE = part("parts/integers.inc")
INTEGERS = INTEGERS_FILE[:INTEGERS_FILE.index(b"// Sixteen file-scope")]
NODES_FILE = part("full/nodes.inc")
NODES = NODES_FILE[NODES_FILE.index(b"static void release_function") :]
RECORDS_FILE = part("full/records.inc")
RECORDS = function(RECORDS_FILE, b"find_field") + function(RECORDS_FILE, b"layout_query")
LOCALS_FILE = part("full/locals.inc")
LOCALS = function(LOCALS_FILE, b"element") + function(LOCALS_FILE, b"load_local")
STORAGE_FILE = part("full/storage.inc")
STORAGE = b"".join(function(STORAGE_FILE, name) for name in (
    b"object_slot", b"object_value", b"object_size", b"object_bytes", b"address_node",
    b"load_address", b"load_object", b"address_of", b"indexed_node", b"member_node", b"member"))
ENUMS_FILE = part("full/enumfixed.inc")
ENUMS = function(ENUMS_FILE, b"enum_literal")
PARAMETERS_FILE = part("full/parameters.inc")
PARAMETERS = b"".join(function(PARAMETERS_FILE, name) for name in (
    b"unsupported_record", b"pair_literal", b"argument", b"append_argument"))

EXTRACTED_COMPONENTS = {
    "tokens": TOKENS,
    "integers": INTEGERS,
    "nodes": NODES,
    "records": RECORDS,
    "locals": LOCALS,
    "storage": STORAGE,
    "enums": ENUMS,
    "parameters": PARAMETERS,
    "parser": PARSER,
}

PRELUDE = b"""#pragma megados role program
typedef unsigned char uint8_t;
typedef unsigned long uint64_t;
enum token_kind { END, NAME, NUMBER };
enum scalar_type { NONE, BOOL, CHAR, I8, U8, I16, U16, I32, U32, I64, U64 };
enum linkage_kind { DEFINED, DECLARED, IMPORTED, EXPORTED };
enum ir_kind { LITERAL, CONVERT, PARAM, CALL, NEGATE, SELECT, LOCAL, GUARD, LOOP };
enum fixture_limit { NODES = 256, DEPTH = 24 };
struct translation { unsigned signatures, exports, labels, peak; };
static struct translation unit[1] = {0};
struct function_ir {
    unsigned symbol, parameters, count, expression_type, root;
    unsigned locals, slots;
};
static struct function_ir body[1] = {0};
static uint8_t scope_base[16];
static uint8_t scope_slots[16];
static unsigned scope_depth;
static unsigned control_depth;
static unsigned active_slots;
static uint8_t workspace[1024];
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
static unsigned OP_NOT_EQUAL;
static uint8_t op[256];
static uint8_t type[256];
static uint64_t origin[256];
static uint64_t arg[256];
static uint64_t right[256];
static uint64_t other[256];
static unsigned depth;
static uint64_t names[64];
static uint8_t spellings[2048];
static uint64_t results[64];
static uint64_t params[64];
static uint64_t linkage[64];
static uint64_t local_names[9];
static uint64_t base_slot[9];
static uint64_t width[9];
static uint64_t cell_type[9];
static uint64_t ready[9];
static uint64_t records[400];
static unsigned tags;
static unsigned fields;
static unsigned constants;
static unsigned objects;
static unsigned local_values[9];
static unsigned word_values[2];
long read_byte(void);
long write_byte(long byte);
long write_log_byte(long byte);
static unsigned expression(unsigned min);
static unsigned object_bytes(unsigned at);
static void fail(unsigned at, const char *why) {
    if (!error) { bad = at; error = why; }
}
"""

ADAPTER = b"""static unsigned name(void) {
    unsigned at = start;
    if (token != NAME) fail(at, "expected identifier");
    else next();
    return at;
}

static unsigned span(unsigned at) {
    unsigned i = at;
    while (i < length && (letter(workspace[i]) || digit(workspace[i]))) i += 1;
    return i - at;
}
static bool same(unsigned a, unsigned b) {
    unsigned n = span(a);
    if (n != span(b)) return false;
    unsigned i = 0;
    while (i < n && workspace[a+i] == workspace[b+i]) i += 1;
    return i == n;
}
static unsigned lookup(unsigned at) {
    unsigned i = 1;
    while (i <= unit[0].signatures && !same(names[i], at)) i += 1;
    return i <= unit[0].signatures ? i : 0;
}
static unsigned find_tag(unsigned at) {
    unsigned i = 0;
    while (i < tags && !same(records[i*5], at)) i += 1;
    return i < tags ? i : 16;
}
static unsigned local_index(unsigned at) {
    unsigned i = 1;
    while (i <= body[0].locals && !same(local_names[i], at)) i += 1;
    return i <= body[0].locals ? i : 0;
}
static unsigned enumerator(unsigned at) {
    unsigned i = 0;
    while (i < constants && !same(records[272+i] & 65535, at)) i += 1;
    return i < constants ? i + 1 : 0;
}

"""

DRIVER = b"""static void output_word(unsigned value) {
    if (write_byte(value & 255u)) return;
    if (write_byte((value >> 8u) & 255u)) return;
    if (write_byte((value >> 16u) & 255u)) return;
    if (write_byte((value >> 24u) & 255u)) return;
}
static void log_text(const char *text) {
    unsigned i = 0;
    while (text[i]) { if (write_log_byte(text[i])) return; i += 1; }
    if (write_log_byte(0)) return;
}
static unsigned find_text(const char *text) {
    unsigned at = 0;
    while (at < length) {
        unsigned i = 0;
        while (text[i] && at + i < length && workspace[at+i] == text[i]) i += 1;
        if (!text[i] && (at + i == length || !letter(workspace[at+i]))) return at;
        at += 1;
    }
    return length;
}
static unsigned evaluate(unsigned id) {
    unsigned kind = op[id];
    unsigned a = arg[id];
    unsigned b = right[id];
    if (kind == LITERAL) return a;
    if (kind == CONVERT) return evaluate(a);
    if (kind == PARAM || kind == LOCAL) return local_values[a];
    if (kind == '&') return 4096;
    if (kind == '[') return evaluate(a) + evaluate(b) * other[id];
    if (kind == '@') return word_values[(evaluate(a)-4096) / 8];
    if (kind == '>') return 7;
    if (kind == CALL) return evaluate(a) * 2;
    if (kind == SELECT) return evaluate(a) ? evaluate(b) : evaluate(other[id]);
    if (kind == NEGATE) return 0u - evaluate(a);
    if (kind == '!') return !evaluate(a);
    if (kind == '+') return evaluate(a) + evaluate(b);
    if (kind == '-') return evaluate(a) - evaluate(b);
    if (kind == '*') return evaluate(a) * evaluate(b);
    if (kind == OP_EQUAL) return evaluate(a) == evaluate(b);
    if (kind == OP_NOT_EQUAL) return evaluate(a) != evaluate(b);
    if (kind == OP_LOGICAL_AND) return evaluate(a) && evaluate(b);
    if (kind == OP_LOGICAL_OR) return evaluate(a) || evaluate(b);
    fail(origin[id], "driver operation");
    return 0;
}
static void reset_expression(void) {
    TOKEN_ARROW = 128; TOKEN_SHIFT_LEFT = 129; TOKEN_SHIFT_RIGHT = 130;
    TOKEN_NOT_EQUAL = 161; TOKEN_LOGICAL_AND = 166; TOKEN_LESS_EQUAL = 188;
    TOKEN_EQUAL = 189; TOKEN_GREATER_EQUAL = 190; TOKEN_LOGICAL_OR = 252;
    OP_LESS = 16; OP_LESS_EQUAL = 17; OP_GREATER = 18; OP_GREATER_EQUAL = 19;
    OP_EQUAL = 20; OP_LOGICAL_AND = 21; OP_LOGICAL_OR = 22;
    OP_SHIFT_LEFT = 23; OP_SHIFT_RIGHT = 24; OP_BIT_AND = 25;
    OP_NOT_EQUAL = 31;
    file_begin = 0; limit = length; line_head = 0; pos = 0; start = 0;
    token = END; number = 0; number_type = NONE; error = 0; bad = 0;
    release_function();
    unit[0].signatures = 1; unit[0].exports = 0; unit[0].labels = 0; unit[0].peak = 0;
    names[1] = find_text("twice"); results[1] = U32; params[1] = U32;
    local_names[1] = find_text("flag"); base_slot[1] = 1; width[1] = 0;
    cell_type[1] = BOOL; ready[1] = 1; local_values[1] = 1;
    local_names[2] = find_text("box"); base_slot[2] = 2; width[2] = 0;
    cell_type[2] = U64 + 1 + 32; ready[2] = 1; local_values[2] = 4096;
    body[0].locals = 2; body[0].slots = 2;
    tags = 1; fields = 1; constants = 0; objects = 1;
    records[0] = find_text("box"); records[1] = 80; records[2] = 83;
    records[3] = 8; records[4] = 8;
    records[80] = find_text("value"); records[81] = 0; records[82] = U64;
    records[336] = find_text("words"); records[337] = U64; records[338] = 2;
    word_values[0] = 4; word_values[1] = 5;
    next();
}
static void parse_one(unsigned count) {
    length = 0; error = 0; bad = 0;
    while (length < count && !error) {
        long c = read_byte();
        if (c < 0) { error = "short frame"; bad = length; }
        if (!error) { workspace[length] = c; length += 1; }
    }
    if (!error) reset_expression();
    unsigned root = error ? 0 : expression(1);
    if (!error && token != END) fail(start, "trailing token");
    unsigned answer = error ? 0 : evaluate(root);
    if (!error) {
        output_word(body[0].count); output_word(root); output_word(type[root]); output_word(answer);
        unsigned i = 1;
        while (i <= body[0].count) {
            output_word(op[i]); output_word(type[i]); output_word(origin[i]);
            output_word(arg[i]); output_word(right[i]); output_word(other[i]);
            i += 1;
        }
    } else {
        if (write_log_byte(bad & 255u)) return;
        if (write_log_byte((bad >> 8u) & 255u)) return;
        if (write_log_byte((bad >> 16u) & 255u)) return;
        if (write_log_byte((bad >> 24u) & 255u)) return;
        log_text(error);
    }
}
long stream_main(void) {
    long count = read_byte();
    while (-1 < count) { parse_one(count); count = read_byte(); }
    return 0;
}
"""

SOURCE = (PRELUDE + TOKENS + INTEGERS + NODES + ADAPTER + RECORDS + LOCALS +
          STORAGE + ENUMS + PARAMETERS + PARSER + DRIVER)
