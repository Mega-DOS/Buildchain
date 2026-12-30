// experiments/ccstream/bootstrap.c | Complete Stage 0 replacement-CC source.
// Self-contained source for the preprocessing-free bootstrap compiler.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
typedef unsigned char uint8_t;
typedef unsigned long uint64_t;
typedef int int32_t;
typedef long int64_t;

enum { SPACE = 496 * 1024, STACK = 256 * 1024 };
enum { TAG, TAG2, TABLE, TABLE2, POINTERS, SPECIAL_COUNT };
enum type { BOOL, BYTE, INT, UINT, LONG, U64, BYTES, U64PTR,
            OPAQUE, CHARS, RECORD, RECORD2, NIL };
static uint8_t arena[SPACE];
static uint8_t digits[20];
static uint64_t locals[32];
static uint64_t funcs[128];
static uint64_t constants[32];
static uint64_t values[32];
static uint64_t fields[16];
static uint64_t fields2[16];
static uint64_t byte_names[8];
static uint64_t byte_meta[8];
static uint64_t wide_names[16];
static uint64_t wide_extents[16];
static uint64_t global_names[64];
static uint64_t global_types[64];
static uint64_t signatures[128];
static uint64_t types[32];
static uint64_t special_names[SPECIAL_COUNT];
static unsigned end;
static unsigned pos;
static unsigned used;
static unsigned nlocal;
static unsigned nfunc;
static unsigned labels;
static unsigned depth;
static unsigned current_function;
static unsigned line;
static unsigned live;
static unsigned slots;
static unsigned nconstant;
static unsigned nfield;
static unsigned chars;
static unsigned prefix;
static unsigned stride;
static unsigned rows;
static unsigned npointers;
static unsigned nfield2;
static unsigned stride2;
static unsigned rows2;
static unsigned nbyte_object;
static unsigned nwide_object;
static unsigned nglobal_object;
static unsigned byte_type;
static unsigned wide_type;
static unsigned signed_word_type;
static unsigned signed_wide_type;
static unsigned stream_entry;
static unsigned ordinary_entry;
static unsigned imports;
static unsigned diagnostic_declared;
static unsigned log_lost;
static const char *error;

long have_input(void);
long have_output(void);
long have_log(void);
long read_byte(void);
long write_byte(long byte);
long write_log_byte(long byte);

static uint64_t token(unsigned at, unsigned len) {
    return ((uint64_t)at << 32) | len;
}
static unsigned token_at(uint64_t name) { return name >> 32; }
static unsigned token_len(uint64_t name) { return name; }
static void fail(const char *message) { if (!error) error = message; }

static bool send(unsigned role, const void *data, unsigned n) {
    const uint8_t *bytes = data;
    for (unsigned i = 0; i < n; ++i) {
        long status = role == 2 ? write_byte(bytes[i]) : write_log_byte(bytes[i]);
        if (status) return false;
    }
    return true;
}
static void log_text(const char *s) {
    unsigned n = 0;
    while (s[n]) { n += 1; }
    if (!log_lost && !send(3, s, n)) log_lost = true;
}
static void emit_byte(unsigned c) {
    if (error) return;
    if (used == SPACE) fail("arena exhausted");
    else {
        arena[used] = c;
        used += 1;
    }
}
static void emit(const char *s) {
    unsigned i = 0;
    while (s[i]) {
        emit_byte(s[i]);
        i += 1;
    }
}
static void number(unsigned x, bool log) {
    unsigned i = 20;
    i = i - 1;
    unsigned quotient = x / 10;
    digits[i] = '0' + x - quotient * 10;
    x = quotient;
    while (x) {
        i = i - 1;
        quotient = x / 10;
        digits[i] = '0' + x - quotient * 10;
        x = quotient;
    }
    if (log) {
        if (!log_lost && !send(3, digits+i, 20-i)) log_lost = true;
    } else {
        while (i < 20) {
            emit_byte(digits[i]);
            i += 1;
        }
    }
}
static void signed_number(int64_t x) {
    if (x < 0) {
        emit("-");
        number((unsigned)(0-(uint64_t)x), false);
    } else {
        number((unsigned)x, false);
    }
}
static bool enter(void) {
    depth += 1;
    if (depth > 64) fail("nesting limit");
    return !error;
}
static bool digit(unsigned c) { return c >= '0' && c <= '9'; }
static bool letter(unsigned c) {
    return c == '_' || (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z');
}
static void check_lines(void) {
    unsigned first = 0;
    pos = 0;
    while (pos < end) {
        if (arena[pos] == 13 && (pos + 1 == end || arena[pos+1] != 10)) {
            fail("bare carriage return");
            return;
        }
        if (arena[pos] == 10) {
            unsigned at = pos;
            while (at > first && (arena[at-1] == 13 || arena[at-1] == ' ' ||
                                  arena[at-1] == 9)) { at = at - 1; }
            if (at > first && arena[at-1] == 92) {
                fail("line continuation unsupported");
                return;
            }
            first = pos + 1;
            line += 1;
        }
        pos += 1;
    }
    pos = 0;
    line = 1;
}
static unsigned skip_space(void) {
    while (!error && pos < end) {
        unsigned c = arena[pos];
        if (c == '/' && pos + 1 < end && arena[pos+1] == '/') {
            while (pos < end && arena[pos] != 10) { pos += 1; }
        } else if (c == '/' && pos + 1 < end && arena[pos+1] == '*') {
            pos += 2;
            while (pos + 1 < end && !(arena[pos] == '*' && arena[pos+1] == '/')) {
                if (arena[pos] == 10) line += 1;
                pos += 1;
            }
            if (pos + 1 >= end) {
                fail("unterminated comment");
                return 0;
            }
            pos += 2;
        } else {
            if (c == 10) line += 1;
            else if (c != ' ' && c != 13 && c != 9) return c;
            pos += 1;
        }
    }
    return 0;
}
static unsigned peek(void) {
    unsigned c = skip_space();
    if ((c == '+' || c == '-') && pos+1 < end && arena[pos+1] == c) {
        fail("increment or decrement unsupported");
        return 0;
    }
    return c;
}
static bool take(unsigned c) {
    if (peek() != c) return false;
    pos += 1;
    return true;
}
static void need(unsigned c) {
    if (!take(c)) fail(c == ';' ? "expected ';'" : "missing punctuation");
}
static bool keyword(const char *word) {
    if (!peek() && error) return false;
    if (error) return false;
    unsigned i = pos;
    unsigned j = 0;
    while (word[j]) {
        if (i == end || arena[i] != word[j]) return false;
        i += 1;
        j += 1;
    }
    if (i < end && (letter(arena[i]) || digit(arena[i]))) return false;
    pos = i;
    return true;
}
static bool named(uint64_t id, const char *s) {
    unsigned i = 0;
    while (i < token_len(id) && s[i] && arena[token_at(id)+i] == s[i]) { i += 1; }
    return i == token_len(id) && !s[i];
}
static uint64_t ident(void) {
    if (!letter(peek())) fail("expected identifier");
    unsigned start = pos;
    while (pos < end && (letter(arena[pos]) || digit(arena[pos]))) { pos += 1; }
    uint64_t id = token(start, pos-start);
    if (token_len(id) > 127) fail("identifier too long");
    static const uint8_t reserved[] =
        "auto bool break case char const constexpr continue default do double else enum extern "
        "false float for goto if inline int long nullptr register restrict return short signed "
        "sizeof static static_assert struct switch thread_local true typedef typeof typeof_unqual "
        "union unsigned void volatile while alignas alignof diagnose ";
    if ((byte_type && named(id, "uint8_t")) || (wide_type && named(id, "uint64_t")) ||
        (signed_word_type && named(id, "int32_t")) ||
        (signed_wide_type && named(id, "int64_t"))) fail("type name as identifier");
    if (token_len(id) && arena[start] == '_') fail("leading underscore unsupported");
    unsigned at = 0;
    while (at < sizeof reserved - 1) {
        unsigned stop = at;
        while (reserved[stop] != ' ') { stop += 1; }
        if (token_len(id) == stop-at) {
            unsigned i = 0;
            while (i < token_len(id) && arena[start+i] == reserved[at+i]) { i += 1; }
            if (i == token_len(id)) fail("reserved name");
        }
        at = stop + 1;
    }
    return id;
}
static int32_t lookup(uint64_t id, const uint64_t *names, unsigned n) {
    for (unsigned i = 0; i < n; ++i) {
        if (token_len(names[i]) != token_len(id)) continue;
        unsigned k = 0;
        while (k < token_len(id) &&
               arena[token_at(id)+k] == arena[token_at(names[i])+k]) { k += 1; }
        if (k == token_len(id)) return i;
    }
    return -1;
}
static void symbol(uint64_t id) {
    for (unsigned i = 0; i < token_len(id); ++i) emit_byte(arena[token_at(id)+i]);
}
static void slot(int32_t i) {
    if (i < 0) {
        fail("undeclared local");
        return;
    }
    emit("-");
    number(8u * (i+1), false);
    emit("(%rbp)");
}
static bool global_name(uint64_t id) {
    return lookup(id, byte_names, nbyte_object) >= 0 ||
           lookup(id, wide_names, nwide_object) >= 0 ||
           lookup(id, global_names, nglobal_object) >= 0 ||
           lookup(id, special_names+TABLE, SPECIAL_COUNT-TABLE) >= 0 ||
           lookup(id, constants, nconstant) >= 0;
}
static int32_t global_object(uint64_t id) {
    return lookup(id, global_names, nglobal_object);
}
static void define_global(uint64_t id, unsigned type) {
    if (nglobal_object == 64 || global_name(id)) {
        fail("duplicate or excess scalar");
        return;
    }
    global_names[nglobal_object] = id;
    global_types[nglobal_object] = type;
    nglobal_object += 1;
    emit(".bss\n"); symbol(id); emit(":\n .zero ");
    number(type <= UINT ? 4 : 8, false); emit("\n.text\n");
}
static int32_t byte_object(uint64_t id) {
    return lookup(id, byte_names, nbyte_object);
}
static int32_t wide_object(uint64_t id) {
    return lookup(id, wide_names, nwide_object);
}
static void define(uint64_t id, unsigned type) {
    if (nlocal == 32 || lookup(id, locals, nlocal) >= 0 || global_name(id)) {
        fail("duplicate or excess local");
        return;
    }
    locals[nlocal] = id;
    types[nlocal] = type;
    nlocal += 1;
    if (nlocal > slots) slots = nlocal;
}
static unsigned signature_result(unsigned function) { return signatures[function] & 255; }
static unsigned signature_count(unsigned function) { return (signatures[function] >> 8) & 255; }
static unsigned signature_arg(unsigned function, unsigned argument) {
    return (signatures[function] >> (16 + 8*argument)) & 255;
}
static bool signature_defined(unsigned function) { return signatures[function] >> 63; }
static void signature_start(unsigned function, unsigned result) {
    signatures[function] = result;
}
static void signature_add(unsigned function, unsigned argument, unsigned type) {
    uint64_t encoded = type;
    if (!argument) encoded = encoded << 16;
    else if (argument == 1) encoded = encoded << 24;
    else encoded = encoded << 32;
    signatures[function] = signatures[function] | encoded;
}
static void signature_finish(unsigned function, unsigned count) {
    signatures[function] = signatures[function] | ((uint64_t)count << 8);
}
static void signature_define(unsigned function) {
    signatures[function] = signatures[function] | ((uint64_t)1 << 63);
}
static void convert(unsigned type) {
    if (type == BYTE) emit(" movzbq %al, %rax\n");
    else if (type == INT) emit(" movslq %eax, %rax\n");
    else if (type == UINT) emit(" movl %eax, %eax\n");
    if (type == BOOL) emit(" testq %rax, %rax\n setne %al\n movzbq %al, %rax\n");
}
static void assign(unsigned dst, unsigned src) {
    if (src == NIL && dst >= BYTES) return;
    if (dst != src && (src >= BYTES || dst >= BYTES) &&
        !(dst == OPAQUE && src >= BYTES) && !(src == OPAQUE && dst == BYTES))
        fail("incompatible pointer");
    if (dst != src) convert(dst);
}
// Fixed slots leave the 16-byte-aligned stack unchanged across nested calls.
static void save_value(void) {
    emit(" movq %rax, "); slot(nlocal + live); emit("\n");
    live += 1;
    if (nlocal + live > slots) slots = nlocal + live;
}
static void restore(const char *reg) {
    live = live - 1;
    emit(" movq "); slot(nlocal + live); emit(", "); emit(reg); emit("\n");
}
static unsigned expr(unsigned min);
static unsigned call(uint64_t id) {
    long found = lookup(id, funcs, nfunc);
    if (found < 0) {
        fail("call to undeclared function");
        return INT;
    }
    unsigned function = found;
    unsigned count = signature_count(function);
    for (unsigned i = 0; i < count; ++i) {
        if (i) { save_value(); need(','); }
        assign(signature_arg(function, i), expr(1));
    }
    need(')');
    if (take('(')) fail("called result");
    if (count == 3) {
        emit(" movq %rax, %rdx\n");
        restore("%rsi"); restore("%rdi");
    } else if (count == 2) {
        emit(" movq %rax, %rsi\n");
        restore("%rdi");
    } else if (count) emit(" movq %rax, %rdi\n");
    emit(" call "); symbol(id); emit("\n");
    unsigned result = signature_result(function);
    convert(result);
    return result;
}
static unsigned decimal(void) {
    unsigned value = 0;
    if (!digit(peek())) fail("expected decimal constant");
    while (digit(peek())) {
        unsigned d = arena[pos] - '0';
        pos += 1;
        if (value > (4294967295u - d) / 10) fail("constant out of range");
        else value = value * 10 + d;
    }
    return value;
}
static unsigned term(void) {
    unsigned value = 0;
    if (letter(peek())) {
        uint64_t id = ident();
        long i = lookup(id, constants, nconstant);
        if (i < 0 || (int64_t)values[i] < 0 || values[i] > 4294967295u)
            fail("expected unsigned constant");
        else value = values[i];
    } else if (peek() == '0' && pos+1 < end && arena[pos+1] == 'x') {
        pos += 2;
        unsigned first = pos;
        while (digit(peek()) || (peek() >= 'a' && peek() <= 'f')) {
            unsigned c = arena[pos]; pos += 1;
            if (pos-first > 8) fail("hex constant too large");
            value = 16*value + (digit(c) ? c-'0' : c-'a'+10);
        }
        if (pos == first) fail("expected hex digit");
    } else {
        value = decimal();
    }
    return value;
}
static unsigned constant(void) {
    unsigned value = term();
    while (peek() == '*' || peek() == '+' || peek() == '-') {
        unsigned op = arena[pos];
        pos += 1;
        unsigned right = term();
        if (op == '*' && right && value > 4294967295u / right) fail("constant out of range");
        else if (op == '+' && value > 4294967295u - right) fail("constant out of range");
        else if (op == '-' && value < right) fail("constant out of range");
        else if (op == '*') value = value * right;
        else if (op == '+') value = value + right;
        else value = value - right;
    }
    return value;
}
static int64_t enum_product(void) {
    bool minus = take('-');
    uint64_t value = term();
    while (take('*')) {
        value = value * term();
        if (value > 4294967295u) fail("enum product out of range");
    }
    if (!minus && value > 2147483647) fail("enum value out of range");
    if (minus && value > 2147483648u) fail("enum value out of range");
    return minus ? 0-(int64_t)value : (int64_t)value;
}
static int64_t enum_constant(void) {
    int64_t value = enum_product();
    while (peek() == '+' || peek() == '-') {
        bool subtract = take('-');
        if (!subtract) need('+');
        int64_t right = enum_product();
        if (subtract) right = 0-right;
        if ((right > 0 && value > 2147483647-right) ||
            (right < 0 && value < (-2147483647-1)-right)) fail("enum value out of range");
        else value = value + right;
    }
    return value;
}
static void enumeration(void) {
    if (letter(peek())) { uint64_t ignored = ident(); if (!token_len(ignored)) return; }
    need('{');
    int64_t next = 0;
    bool more = true;
    while (!error && more) {
        uint64_t name = ident();
        if (nconstant == 32 || global_name(name)) {
            fail("duplicate or excess constant");
            return;
        }
        if (take('=')) next = enum_constant();
        if (next < -2147483647-1 || next > 2147483647) {
            fail("enum value out of range");
            return;
        }
        constants[nconstant] = name;
        values[nconstant] = next;
        nconstant += 1;
        next = next + 1;
        more = take(',');
    }
    need('}'); need(';');
}
static void record_type(void) {
    bool second = token_len(special_names[TAG]);
    if (token_len(special_names[TAG2])) {
        fail("two record types");
        return;
    }
    uint64_t name = ident();
    if (second) special_names[TAG2] = name;
    else special_names[TAG] = name;
    need('{');
    unsigned count = second ? nfield2 : nfield;
    if (!second) {
        if (!keyword("char")) fail("expected char array");
        fields[count] = ident(); count += 1;
        need('['); chars = constant(); need(']'); need(';');
        if (!chars || chars > 128) fail("name extent");
        prefix = (chars + 3) & 4294967292u;
    }
    while (keyword("unsigned")) {
        bool more = true;
        while (more) {
            uint64_t member_name = ident();
            long duplicate = second ? lookup(member_name, fields2, count) :
                                      lookup(member_name, fields, count);
            if (count == 16 || duplicate >= 0) {
                fail("duplicate or excess field");
                return;
            }
            if (second) fields2[count] = member_name;
            else fields[count] = member_name;
            count += 1;
            more = take(',');
        }
        need(';');
    }
    if (count < (second ? 1u : 2u)) fail("expected unsigned fields");
    if (second) {
        nfield2 = count;
        stride2 = count * 4;
    } else {
        nfield = count;
        stride = prefix + (count-1)*4;
    }
    need('}'); need(';');
}
static void data_byte(unsigned n) {
    emit(" .byte "); number(n, false); emit("\n");
}
static void record_array(void) {
    uint64_t type_name = ident();
    bool second = lookup(type_name, special_names+TAG2, 1) >= 0;
    if (lookup(type_name, special_names+TAG, 1) < 0 && !second) {
        fail("unknown record type");
        return;
    }
    bool pointer = take('*');
    uint64_t id = ident();
    if (global_name(id) ||
        (pointer ? token_len(special_names[POINTERS]) :
         second ? token_len(special_names[TABLE2]) : token_len(special_names[TABLE]))) {
        fail("duplicate array");
        return;
    }
    need('[');
    if (pointer) {
        if (second) fail("second record pointer array unsupported");
        special_names[POINTERS] = id;
        npointers = constant();
        if (!npointers || npointers > 65536) fail("pointer array extent");
        need(']'); need(';');
        emit(".bss\n"); symbol(id); emit(":\n .zero ");
        number(8*npointers, false); emit("\n.text\n");
        return;
    }
    if (second) {
        special_names[TABLE2] = id;
        rows2 = constant();
        if (!rows2 || rows2 > 65536) fail("record array extent");
        need(']'); need(';');
        emit(".bss\n"); symbol(id); emit(":\n .zero ");
        number(stride2*rows2, false); emit("\n.text\n");
        return;
    }
    special_names[TABLE] = id;
    need(']'); need('='); need('{');
    emit(".data\n"); symbol(id); emit(":\n");
    bool more = true;
    while (more) {
        need('{'); need('.');
        if (lookup(ident(), fields, nfield) != 0) fail("expected first member");
        need('='); need('"');
        unsigned count = 0;
        while (!error && pos < end && arena[pos] != '"') {
            unsigned c = arena[pos]; pos += 1;
            count += 1;
            if (c < ' ' || c > '~' || c == 92 || count >= chars) fail("invalid name literal");
            else data_byte(c);
        }
        need('"'); need(',');
        while (!error && count < prefix) {
            data_byte(0);
            count += 1;
        }
        unsigned attr = constant();
        for (unsigned i = 0; i < 4; ++i) data_byte((attr >> (8*i)) & 255);
        emit(" .zero "); number(stride-prefix-4, false); emit("\n");
        need('}');
        rows += 1;
        more = take(',');
    }
    need('}'); need(';');
    emit(".text\n");
}
static void address(uint64_t id, unsigned offset) {
    emit(" leaq "); symbol(id); emit("(%rip), %rax\n");
    if (offset) {
        emit(" addq $"); number(offset, false); emit(", %rax\n");
    }
}
static void label(unsigned n) { emit(".L"); number(n, false); }
static void place(unsigned n) { label(n); emit(":\n"); }
static void jump(const char *op, unsigned n) { emit(op); label(n); emit("\n"); }
static void branch_false(unsigned n) {
    emit(" testq %rax, %rax\n");
    jump(" je ", n);
}
static void indexed_object_address(uint64_t id, unsigned width, unsigned extent) {
    need('[');
    unsigned start = pos;
    unsigned saved_line = line;
    long local = -1;
    if (letter(peek())) local = lookup(ident(), locals, nlocal);
    if (local >= 0) {
        if (types[local] != UINT) fail("expected unsigned index");
        address(id, 0);
        emit(" movq $"); number(width, false); emit(", %rcx\n movq ");
        slot(local); emit(", %rdx\n imulq %rdx, %rcx\n addq %rcx, %rax\n");
    } else {
        pos = start;
        line = saved_line;
        unsigned i = constant();
        if (i >= extent) fail("index out of range");
        address(id, width*i);
    }
    need(']');
}
static void indexed_address(bool pointer) {
    indexed_object_address(pointer ? special_names[POINTERS] : special_names[TABLE],
                           pointer ? 8 : stride, pointer ? npointers : rows);
}
static unsigned member(bool second, bool store) {
    unsigned count = second ? nfield2 : nfield;
    uint64_t name = ident();
    long field = second ? lookup(name, fields2, count) : lookup(name, fields, count);
    if (field < 0) {
        fail("unknown field");
        return INT;
    }
    if (!second && !field) {
        if (store) fail("array field is not assignable");
        return CHARS;
    }
    emit(" addq $");
    number(second ? (unsigned)field*4 : prefix + ((unsigned)field-1)*4, false);
    emit(", %rax\n");
    if (!store) emit(" movl (%rax), %eax\n");
    return UINT;
}
static long hex_value(unsigned c) {
    if (digit(c)) return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}
static unsigned string_byte(void) {
    if (pos == end || arena[pos] == '"') {
        fail("expected string byte");
        return 0;
    }
    unsigned value = arena[pos]; pos += 1;
    if (value != 92) return value;
    if (pos == end) {
        fail("unterminated escape");
        return 0;
    }
    unsigned c = arena[pos]; pos += 1;
    if (c == 'n') return 10;
    if (c == 'r') return 13;
    if (c == 't') return 9;
    if (c == 92 || c == '"') return c;
    if (c == 'x') {
        long first = pos < end ? hex_value(arena[pos]) : -1;
        if (first < 0) {
            fail("expected hex escape");
            return 0;
        }
        value = first;
        pos += 1;
        while (pos < end && hex_value(arena[pos]) >= 0) {
            value = 16*value + (unsigned)hex_value(arena[pos]);
            pos += 1;
            if (value > 255) fail("byte escape out of range");
        }
        return value;
    }
    if (c >= '0' && c <= '7') {
        value = c - '0';
        for (unsigned i = 1; i < 3 && pos < end &&
             arena[pos] >= '0' && arena[pos] <= '7'; ++i) {
            value = 8*value + arena[pos] - '0';
            pos += 1;
        }
        return value;
    }
    fail("unsupported escape");
    return 0;
}
static unsigned literal(void) {
    unsigned id = labels;
    labels += 1;
    emit(".rdata\n"); place(id);
    bool more = true;
    while (more) {
        while (!error && pos < end && arena[pos] != '"') {
            data_byte(string_byte());
        }
        need('"');
        more = take('"');
    }
    data_byte(0);
    emit(".text\n leaq "); label(id); emit("(%rip), %rax\n");
    return CHARS;
}
// The immediate is signed, but a high word denotes either unsigned or long.
static unsigned literal_type(unsigned start, unsigned value) {
    if (keyword("u")) return UINT;
    if (value <= 2147483647) return INT;
    return arena[start] == '0' ? UINT : LONG;
}
static unsigned primary(void) {
    if (take('(')) {
        unsigned cast = NIL;
        if (keyword("unsigned")) cast = UINT;
        else if (wide_type && keyword("uint64_t")) cast = U64;
        else if (signed_wide_type && keyword("int64_t")) cast = LONG;
        else if (signed_word_type && keyword("int32_t")) cast = INT;
        if (cast != NIL) {
            need(')');
            if (expr(11) >= BYTES) fail("unsupported pointer cast");
            convert(cast);
            return cast;
        }
        unsigned type = expr(1);
        need(')');
        return type;
    }
    if (take(39)) {
        unsigned value = pos < end ? arena[pos] : 0;
        pos += 1;
        if (!value || value == 92 || value == 39 || value < ' ' || value > '~')
            fail("unsupported character literal");
        need(39);
        emit(" movq $"); number(value, false); emit(", %rax\n");
        return INT;
    }
    if (take('"')) return literal();
    if (keyword("sizeof")) {
        uint64_t id = ident();
        long object = byte_object(id);
        long wide = wide_object(id);
        if (object < 0 && wide < 0) {
            fail("expected array after sizeof");
            return UINT;
        }
        emit(" movq $");
        if (object >= 0) number(byte_meta[object] & 4294967295u, false);
        else number(8*(unsigned)wide_extents[wide], false);
        emit(", %rax\n");
        return UINT;
    }
    if (keyword("nullptr")) {
        emit(" movq $0, %rax\n");
        return NIL;
    }
    if (take('!')) {
        unsigned ignored = expr(11);
        if (ignored == NIL && error) return INT;
        emit(" testq %rax, %rax\n sete %al\n movzbq %al, %rax\n");
        return INT;
    }
    if (take('&')) {
        uint64_t id = ident();
        long local = lookup(id, locals, nlocal);
        if (local >= 0) {
            if (types[local] != U64) fail("expected wide local address");
            emit(" movq %rbp, %rax\n subq $"); number(8*((unsigned)local+1), false);
            emit(", %rax\n");
            return U64PTR;
        }
        if (lookup(id, special_names+TABLE, 1) >= 0) {
            indexed_object_address(special_names[TABLE], stride, rows);
            return RECORD;
        }
        if (lookup(id, special_names+TABLE2, 1) >= 0) {
            indexed_object_address(special_names[TABLE2], stride2, rows2);
            return RECORD2;
        }
        fail("expected record array");
        return RECORD;
    }
    if (take('*')) {
        long local = lookup(ident(), locals, nlocal);
        if (local < 0 || types[local] != U64PTR) fail("expected wide pointer");
        emit(" movq "); slot(local); emit(", %rax\n movq (%rax), %rax\n");
        return U64;
    }
    unsigned c = peek();
    if (take('-') || take('~')) {
        unsigned type = expr(11);
        if (type >= BYTES) fail("unsupported unary pointer operation");
        if (type <= BYTE) type = INT;
        emit(c == '-' ? " negq %rax\n" : " notq %rax\n");
        convert(type);
        return type;
    }
    if (digit(peek())) {
        unsigned start = pos;
        unsigned value = term();
        unsigned type = literal_type(start, value);
        emit(" movq $"); signed_number((int32_t)value); emit(", %rax\n");
        if (value > 2147483647) convert(UINT);
        return type;
    }
    if (keyword("false")) {
        emit(" movq $0, %rax\n");
        return INT;
    }
    if (keyword("true")) {
        emit(" movq $1, %rax\n");
        return INT;
    }
    if (letter(peek())) {
        uint64_t id = ident();
        if (take('(')) return call(id);
        if (lookup(id, special_names+TABLE, 1) >= 0) {
            if (peek() == '[') {
                indexed_address(false);
                if (take('.')) return member(false, false);
                return RECORD;
            }
            address(id, 0);
            return RECORD;
        }
        if (lookup(id, special_names+TABLE2, 1) >= 0) {
            if (peek() == '[') {
                indexed_object_address(special_names[TABLE2], stride2, rows2);
                if (take('.')) return member(true, false);
                return RECORD2;
            }
            address(id, 0);
            return RECORD2;
        }
        if (lookup(id, special_names+POINTERS, 1) >= 0) {
            indexed_address(true);
            emit(" movq (%rax), %rax\n");
            if (take('-')) {
                need('>');
                return member(false, false);
            }
            return RECORD;
        }
        long k = lookup(id, constants, nconstant);
        if (k >= 0) {
            emit(" movq $"); signed_number((int64_t)values[k]); emit(", %rax\n");
            return INT;
        }
        long local = lookup(id, locals, nlocal);
        long object = byte_object(id);
        long wide = wide_object(id);
        if (take('[')) {
            bool local_wide = local >= 0 && types[local] == U64PTR;
            if (object < 0 && wide < 0 && !local_wide &&
                (local < 0 || (types[local] != BYTES && types[local] != CHARS)))
                fail("unknown array");
            if (expr(1) >= BYTES) fail("expected integer index");
            need(']');
            if (wide >= 0) {
                emit(" shlq $3, %rax\n leaq "); symbol(id); emit("(%rip), %rcx\n");
            } else if (local_wide) {
                emit(" shlq $3, %rax\n movq "); slot(local); emit(", %rcx\n");
            } else if (object >= 0) {
                emit(" leaq "); symbol(id); emit("(%rip), %rcx\n");
            } else {
                emit(" movq "); slot(local); emit(", %rcx\n");
            }
            if (wide >= 0 || local_wide)
                emit(" addq %rcx, %rax\n movq (%rax), %rax\n");
            else emit(" addq %rcx, %rax\n movzbq (%rax), %rax\n");
            return wide >= 0 || local_wide ? U64 : INT;
        }
        if (object >= 0) {
            address(id, 0);
            return BYTES;
        }
        if (wide >= 0) {
            address(id, 0);
            return U64PTR;
        }
        long global = global_object(id);
        if (global >= 0) {
            address(id, 0);
            unsigned type = global_types[global];
            if (type <= UINT) emit(" movl (%rax), %eax\n");
            else emit(" movq (%rax), %rax\n");
            if ((type == RECORD || type == RECORD2) && take('-')) {
                need('>');
                return member(type == RECORD2, false);
            }
            convert(type);
            return type;
        }
        if (local < 0) {
            fail("undeclared local");
            return INT;
        }
        emit(" movq "); slot(local); emit(", %rax\n");
        if ((types[local] == RECORD || types[local] == RECORD2) && take('-')) {
            need('>');
            return member(types[local] == RECORD2, false);
        }
        convert(types[local]);
        return types[local];
    }
    fail("expected expression");
    return INT;
}
static unsigned precedence(unsigned c, unsigned next) {
    if (c == '|') return next == '|' ? 2 : 4;
    if (c == '&') return next == '&' ? 3 : 5;
    if ((c == '!' || c == '=') && next == '=') return 6;
    if ((c == '<' || c == '>') && next == c) return 8;
    if (c == '<' || c == '>') return 7;
    if (c == '+' || c == '-') return 9;
    if (c == '*' || c == '/' || c == '%') return 10;
    return 0;
}
static unsigned binary(unsigned c, unsigned left, unsigned right) {
    bool inclusive = c >= 256;
    if (inclusive) c = c - 256;
    bool equality = c == '=' || c == '!';
    if ((left >= BYTES || right >= BYTES) &&
        !(c == '+' && (left == BYTES || left == U64PTR) && right < BYTES) &&
        !(equality && left >= BYTES && right >= BYTES &&
          (left == right || left == NIL || right == NIL)))
        fail("unsupported pointer operation");
    unsigned result = left > right ? left : right;
    if (result <= BYTE) result = INT;
    if (result == UINT && right != UINT) convert(UINT);
    emit(" movq %rax, %rcx\n"); restore("%rax");
    if (c == '+' && left == U64PTR && right < BYTES) emit(" shlq $3, %rcx\n");
    if (result == UINT && left != UINT) convert(UINT);
    if (equality || c == '<' || c == '>') {
        emit(" cmpq %rcx, %rax\n");
        if (!equality && result == U64) {
            if (c == '>') emit(inclusive ? " setae" : " seta");
            else emit(inclusive ? " setbe" : " setb");
        } else if (c == '=') emit(" sete");
        else if (c == '!') emit(" setne");
        else if (c == '>') emit(inclusive ? " setge" : " setg");
        else emit(inclusive ? " setle" : " setl");
        emit(" %al\n movzbq %al, %rax\n");
        return INT;
    }
    if (c == '/' || c == '%') {
        if (result != UINT)
            fail(c == '/' ? "expected unsigned division" : "expected unsigned remainder");
        emit(" movq $0, %rdx\n divl %ecx\n");
        if (c == '%') emit(" movl %edx, %eax\n");
    } else {
        if (c == '+') emit(" addq %rcx, %rax\n");
        else if (c == '-') emit(" subq %rcx, %rax\n");
        else if (c == '|') emit(" orq %rcx, %rax\n");
        else if (c == '&') emit(" andq %rcx, %rax\n");
        else emit(" imulq %rcx, %rax\n");
        convert(result);
    }
    return result;
}
static unsigned expr(unsigned min) {
    if (!enter()) return INT;
    unsigned left = primary();
    while (!error) {
        unsigned c = peek();
        unsigned next = pos+1 < end ? arena[pos+1] : 0;
        unsigned priority = precedence(c, next);
        if (priority < min) {
            if (min == 1 && take('?')) {
                unsigned other = labels; labels += 1;
                unsigned done = labels; labels += 1;
                branch_false(other);
                left = expr(1);
                need(':');
                jump(" jmp ", done);
                place(other);
                unsigned right = expr(1);
                place(done);
                if (left == NIL && right >= BYTES) left = right;
                else if (left != right && !(right == NIL && left >= BYTES)) {
                    if (left < BYTES && right < BYTES) left = left > right ? left : right;
                    else fail("incompatible conditional arms");
                }
                if (left <= BYTE) left = INT;
                if (left == UINT) convert(UINT);
            }
            depth = depth - 1;
            return left;
        }
        pos += 1;
        if (priority <= 3) {
            pos += 1;
            unsigned done = labels; labels += 1;
            // Only the operand that decides the result needs normalization.
            emit(" testq %rax, %rax\n");
            jump(c == '|' ? " jne " : " je ", done);
            unsigned ignored = expr(priority+1);
            if (ignored == NIL && error) return INT;
            place(done);
            convert(BOOL);
            left = INT;
        } else if (priority == 8) {
            pos += 1;
            if (left >= BYTES) fail("shift of pointer");
            if (left <= BYTE) left = INT;
            if (digit(peek())) {
                unsigned count = term();
                bool ignored = keyword("u");
                unsigned following = peek();
                if (ignored && error) return INT;
                if (precedence(following, 0) > priority ||
                    count >= ((left == LONG || left == U64) ? 64u : 32u))
                    fail("expected in-range literal shift");
                emit(c == '<' ? " shlq $" : " shrq $");
                number(count, false); emit(", %rax\n");
                convert(left);
            } else {
                if (c != '>') fail("expected literal left shift");
                save_value();
                unsigned right = expr(priority+1);
                if (right >= BYTES) fail("pointer shift count");
                emit(" movq %rax, %rcx\n"); restore("%rax");
                emit(" shrq %cl, %rax\n");
                convert(left);
            }
        } else if (c == '%' && left < BYTES && digit(peek())) {
            unsigned start = pos;
            unsigned divisor = term();
            if (!divisor || (divisor & (divisor-1))) fail("expected power-of-two remainder");
            unsigned type = literal_type(start, divisor);
            if (left < type) left = type;
            emit(" movq $"); number(divisor-1, false); emit(", %rcx\n");
            // Add mask before rounding negative dividends, then undo the bias.
            if (left == INT || left == LONG)
                emit(" movq %rax, %rdx\n shrq $63, %rdx\n imulq %rcx, %rdx\n"
                     " addq %rdx, %rax\n andq %rcx, %rax\n subq %rdx, %rax\n");
            else emit(" andq %rcx, %rax\n");
            convert(left);
        } else if ((c == '+' || c == '-') && left < BYTES && digit(peek())) {
            unsigned start = pos;
            unsigned saved_line = line;
            unsigned value = term();
            if (value <= 2147483647 && peek() != 'u' && precedence(peek(), 0) <= priority) {
                emit(c == '+' ? " addq $" : " subq $"); number(value, false); emit(", %rax\n");
                if (left <= BYTE) left = INT;
                convert(left);
            } else {
                pos = start;
                line = saved_line;
                save_value();
                unsigned right = expr(priority+1);
                left = binary(c, left, right);
            }
        } else {
            if (next == '=' && (priority == 6 || priority == 7)) pos += 1;
            save_value();
            unsigned right = expr(priority+1);
            if (next == '=') c = c + 256;
            left = binary(c, left, right);
        }
    }
    depth = depth - 1;
    return left;
}

static void diagnostic(void) {
    if (!diagnostic_declared) {
        fail("undeclared diagnose");
        return;
    }
    unsigned done = labels; labels += 1;
    need('('); need('"');
    while (!error && pos < end && arena[pos] != '"') {
        unsigned c = arena[pos]; pos += 1;
        if (c == 92 && pos < end) {
            c = arena[pos]; pos += 1;
            if (c == 'r') c = 13;
            else if (c == 'n') c = 10;
            else if (c != 92 && c != '"') fail("unsupported escape");
        } else if (c < ' ' || c > '~') fail("expected ASCII literal");
        emit(" movq $"); number(c, false);
        emit(", %rdi\n call .Ldiagnose\n testq %rax, %rax\n jne ");
        label(done); emit("\n");
    }
    need('"'); need(')'); need(';');
    label(done); emit(":\n");
}
static unsigned pointer_type(void) {
    if (keyword("char")) {
        need('*');
        return CHARS;
    }
    bool bytes = byte_type && keyword("uint8_t");
    bool wide = !bytes && wide_type && keyword("uint64_t");
    if (!bytes && !wide && !keyword("void")) fail("expected byte, wide or void pointer");
    need('*');
    return bytes ? BYTES : wide ? U64PTR : OPAQUE;
}
static void return_value(void) {
    unsigned result = signature_result(current_function);
    if (result == NIL) {
        need(';');
        emit(" leave\n retq\n");
        return;
    }
    assign(result, expr(1)); need(';');
    emit(" leave\n retq\n");
}
static void statements(unsigned resume);
static void local_or_store(void);
static void increment(long i, bool subtract) {
    if (i < 0 || types[i] != UINT) {
        fail("expected unsigned counter");
        return;
    }
    emit(" movq "); slot(i);
    emit(subtract ? ", %rax\n subq $1, %rax\n" : ", %rax\n addq $1, %rax\n");
    emit(" movl %eax, %eax\n movq %rax, ");
    slot(i); emit("\n");
}
static void body(unsigned resume) {
    if (keyword("return")) return_value();
    else if (keyword("continue")) {
        if (resume == 4294967295u) fail("continue outside loop");
        need(';'); jump(" jmp ", resume);
    } else if (take('{')) {
        statements(resume); need('}');
    } else local_or_store();
}
static void conditional(unsigned resume) {
    need('('); unsigned ignored = expr(1); need(')');
    if (ignored == NIL && error) return;
    unsigned done = labels; labels += 1;
    branch_false(done);
    body(resume);
    if (skip_space() == 'e' && keyword("else")) {
        unsigned after = labels; labels += 1;
        jump(" jmp ", after);
        place(done);
        if (keyword("if")) conditional(resume);
        else body(resume);
        done = after;
    }
    place(done);
}
static void counted_loop(void) {
    need('(');
    if (!keyword("unsigned")) fail("expected unsigned counter");
    uint64_t name = ident();
    unsigned index = nlocal;
    unsigned start = labels; labels += 1;
    unsigned step = labels; labels += 1;
    unsigned done = labels; labels += 1;
    need('='); assign(UINT, expr(1)); need(';');
    define(name, UINT);
    emit(" movq %rax, "); slot(index); emit("\n");
    place(start);
    unsigned ignored = expr(1); need(';');
    if (ignored == NIL && error) return;
    branch_false(done);
    if (skip_space() != '+' || pos+1 >= end || arena[pos+1] != '+') fail("expected ++");
    else pos += 2;
    uint64_t counter = ident();
    if (lookup(counter, &name, 1) < 0) fail("wrong counter");
    need(')');
    if (keyword("if")) conditional(step);
    else if (take('{')) {
        statements(step); need('}');
    } else local_or_store();
    place(step);
    increment(index, false);
    jump(" jmp ", start);
    place(done);
    nlocal = index;
}
static bool prefix_increment(void) {
    unsigned change = skip_space();
    if ((change != '+' && change != '-') || pos+1 >= end || arena[pos+1] != change)
        return false;
    pos += 2;
    long local = lookup(ident(), locals, nlocal);
    if (local >= 0 && (types[local] == RECORD || types[local] == RECORD2) && take('-')) {
        need('>');
        emit(" movq "); slot(local); emit(", %rax\n");
        unsigned type = member(types[local] == RECORD2, true);
        if (type != UINT) fail("expected unsigned field");
        emit(change == '-' ?
             " movl (%rax), %ecx\n subq $1, %rcx\n movl %ecx, (%rax)\n" :
             " movl (%rax), %ecx\n addq $1, %rcx\n movl %ecx, (%rax)\n");
    } else increment(local, change == '-');
    need(';');
    return true;
}
static void while_loop(void) {
    unsigned start = labels; labels += 1;
    unsigned done = labels; labels += 1;
    place(start);
    need('('); unsigned ignored = expr(1); need(')');
    if (ignored == NIL && error) return;
    branch_false(done);
    if (!prefix_increment()) {
        need('{'); statements(start); need('}');
    }
    jump(" jmp ", start);
    place(done);
}
static unsigned record_initializer(void) {
    if (!token_len(special_names[POINTERS]) || !letter(peek())) return expr(1);
    if (keyword("nullptr")) {
        emit(" movq $0, %rax\n");
        return NIL;
    }
    unsigned start = pos;
    unsigned saved_line = line;
    uint64_t id = ident();
    if (lookup(id, special_names+POINTERS, 1) >= 0) {
        indexed_address(true);
        if (!take('=')) {
            emit(" movq (%rax), %rax\n");
            return RECORD;
        }
        save_value();
        assign(RECORD, expr(1));
        restore("%rcx");
        emit(" movq %rax, (%rcx)\n");
        return RECORD;
    }
    pos = start;
    line = saved_line;
    return expr(1);
}
static void byte_array(bool writable);
static void local_or_store(void) {
    if (take('*')) {
        long local = lookup(ident(), locals, nlocal);
        if (local < 0 || types[local] != U64PTR) fail("expected wide pointer store");
        emit(" movq "); slot(local); emit(", %rax\n");
        save_value(); need('='); assign(U64, expr(1)); restore("%rcx");
        emit(" movq %rax, (%rcx)\n");
        need(';');
        return;
    }
    if (keyword("static")) {
        bool writable = !keyword("const");
        byte_array(writable);
        return;
    }
    unsigned type = INT;
    if (byte_type && keyword("uint8_t")) type = BYTE;
    else if (keyword("bool")) type = BOOL;
    else if (keyword("unsigned")) type = UINT;
    else if (keyword("long")) type = LONG;
    else if (wide_type && keyword("uint64_t")) type = U64;
    else if (signed_wide_type && keyword("int64_t")) type = LONG;
    else if (signed_word_type && keyword("int32_t")) type = INT;
    else if (keyword("const")) type = pointer_type();
    else if (keyword("struct")) {
        uint64_t record = ident();
        if (lookup(record, special_names+TAG, 1) >= 0) type = RECORD;
        else if (lookup(record, special_names+TAG2, 1) >= 0) type = RECORD2;
        else fail("unknown record type");
        need('*');
    }
    if (type != INT) {
        bool more = true;
        while (more) {
            uint64_t id = ident();
            bool initialized = take('=');
            if (!initialized) {
                if (type != U64) fail("expected initialized local");
                emit(" movq $0, %rax\n");
            } else if (type == RECORD) assign(type, record_initializer());
            else assign(type, expr(1));
            define(id, type);
            emit(" movq %rax, "); slot(nlocal-1); emit("\n");
            more = initialized && type == UINT && take(',');
        }
    } else {
        unsigned start = pos;
        unsigned saved_line = line;
        uint64_t id = ident();
        long object = byte_object(id);
        long wide = wide_object(id);
        if (object >= 0 && take('[')) {
            if (byte_meta[object] >> 63 == 0) fail("read-only byte array");
            if (expr(1) >= BYTES) fail("expected integer index");
            need(']');
            emit(" leaq "); symbol(id); emit("(%rip), %rcx\n addq %rax, %rcx\n movq %rcx, %rax\n");
            save_value(); need('=');
            if (expr(1) >= BYTES) fail("expected byte value");
            restore("%rcx");
            emit(" movb %al, (%rcx)\n");
            need(';');
            return;
        }
        if (wide >= 0 && take('[')) {
            if (expr(1) >= BYTES) fail("expected integer index");
            need(']');
            emit(" shlq $3, %rax\n leaq "); symbol(id);
            emit("(%rip), %rcx\n addq %rax, %rcx\n movq %rcx, %rax\n");
            save_value(); need('='); assign(U64, expr(1)); restore("%rcx");
            emit(" movq %rax, (%rcx)\n");
            need(';');
            return;
        }
        long global = global_object(id);
        if (global >= 0) {
            bool add = take('+');
            need('=');
            unsigned global_type = global_types[global];
            assign(global_type, expr(1));
            if (add) {
                if (global_type != UINT) fail("expected unsigned global accumulator");
                emit(" leaq "); symbol(id);
                emit("(%rip), %rcx\n movl (%rcx), %ecx\n addq %rcx, %rax\n");
                convert(UINT);
            }
            emit(" movq %rax, %rcx\n leaq "); symbol(id);
            emit(global_type <= UINT ?
                 "(%rip), %rax\n movl %ecx, (%rax)\n" :
                 "(%rip), %rax\n movq %rcx, (%rax)\n");
            need(';');
            return;
        }
        if (lookup(id, funcs, nfunc) >= 0 && peek() == '(') {
            pos = start;
            line = saved_line;
            if (expr(1) != NIL) fail("expected void call");
            need(';');
            return;
        }
        long i = lookup(id, locals, nlocal);
        if (i < 0) {
            fail("undeclared local");
            return;
        }
        if ((types[i] == RECORD || types[i] == RECORD2) && take('-')) {
            need('>');
            emit(" movq "); slot(i); emit(", %rax\n");
            unsigned ignored = member(types[i] == RECORD2, true);
            if (ignored == NIL && error) return;
            need('=');
            save_value(); assign(UINT, expr(1)); restore("%rcx");
            emit(" movl %eax, (%rcx)\n");
        } else {
            bool add = take('+');
            need('=');
            if (add && types[i] != UINT) fail("expected unsigned accumulator");
            assign(types[i], expr(1));
            if (add) {
                emit(" movq "); slot(i); emit(", %rcx\n addq %rcx, %rax\n");
                convert(UINT);
            }
            emit(" movq %rax, "); slot(i); emit("\n");
        }
    }
    need(';');
}
static void statements(unsigned resume) {
    if (!enter()) return;
    unsigned base = nlocal;
    bool returned = false;
    while (!error && skip_space() != '}') {
        if (prefix_increment()) continue;
        if (keyword("return")) {
            returned = true;
            return_value();
            if (peek() != '}') fail("expected end of block after return");
        } else if (keyword("continue")) {
            if (resume == 4294967295u) fail("continue outside loop");
            need(';'); jump(" jmp ", resume);
        } else if (keyword("for")) counted_loop();
        else if (keyword("if")) conditional(resume);
        else if (keyword("while")) while_loop();
        else if (keyword("diagnose")) diagnostic();
        else local_or_store();
    }
    nlocal = base;
    if (depth == 1 && !returned) {
        if (signature_result(current_function) == NIL) emit(" leave\n retq\n");
        else fail("expected final return");
    }
    depth = depth - 1;
}

static void byte_array(bool writable) {
    if (!byte_type || !keyword("uint8_t")) {
        fail("expected byte array");
        return;
    }
    if (nbyte_object == 8) {
        fail("byte object limit");
        return;
    }
    uint64_t name = ident();
    if (global_name(name)) fail("duplicate array");
    if (lookup(name, funcs, nfunc) >= 0) fail("duplicate name");
    need('[');
    unsigned extent = 0;
    if (peek() != ']') extent = constant();
    need(']');
    unsigned object = nbyte_object;
    nbyte_object += 1;
    byte_names[object] = name;
    byte_meta[object] = extent;
    if (writable) byte_meta[object] = byte_meta[object] | ((uint64_t)1 << 63);
    if (!take('=')) {
        if (!writable || !extent) fail("expected initialized or sized byte array");
        need(';');
        emit(".bss\n"); symbol(name); emit(":\n .zero ");
        number(extent, false); emit("\n.text\n");
        return;
    }
    if (writable) fail("writable byte initializer unsupported");
    emit(".rdata\n"); symbol(name); emit(":\n");
    unsigned count = 0;
    if (take('{')) {
        bool more = true;
        while (more) {
            unsigned value = term();
            bool ignored = keyword("u");
            if (ignored && error) return;
            if (value > 255) fail("byte out of range");
            data_byte(value);
            count += 1;
            more = take(',');
        }
        need('}');
    } else {
        if (!take('"')) fail("expected byte initializer");
        bool more = true;
        while (more) {
            while (!error && pos < end && arena[pos] != '"') {
                data_byte(string_byte());
                count += 1;
            }
            need('"');
            more = take('"');
        }
        data_byte(0);
        count += 1;
    }
    if (extent && extent != count) fail("byte array extent mismatch");
    byte_meta[object] = (byte_meta[object] >> 63 << 63) | count;
    need(';');
    emit(".text\n");
}
static void wide_array(void) {
    if (nwide_object == 16) {
        fail("wide array limit");
        return;
    }
    if (!wide_type || !keyword("uint64_t")) {
        fail("expected wide array");
        return;
    }
    uint64_t name = ident();
    if (global_name(name)) fail("duplicate array");
    need('['); unsigned extent = constant(); need(']'); need(';');
    if (!extent) fail("wide array extent");
    wide_names[nwide_object] = name;
    wide_extents[nwide_object] = extent;
    nwide_object += 1;
    emit(".bss\n"); symbol(name); emit(":\n .zero ");
    number(8*extent, false); emit("\n.text\n");
}
static void declaration(void) {
    if (keyword("typedef")) {
        if (nfunc || nbyte_object) fail("expected leading typedef");
        bool unsigned_type = keyword("unsigned");
        if (unsigned_type && !byte_type && keyword("char")) {
            if (!keyword("uint8_t")) fail("expected uint8_t");
            byte_type = true;
        } else if (unsigned_type && !wide_type && keyword("long")) {
            if (!keyword("uint64_t")) fail("expected uint64_t");
            wide_type = true;
        } else if (!unsigned_type && !signed_word_type && keyword("int")) {
            if (!keyword("int32_t")) fail("expected int32_t");
            signed_word_type = true;
        } else if (!unsigned_type && !signed_wide_type && keyword("long")) {
            if (!keyword("int64_t")) fail("expected int64_t");
            signed_wide_type = true;
        } else fail("unsupported typedef");
        need(';');
        return;
    }
    if (keyword("void")) {
        if (!keyword("diagnose") || diagnostic_declared) fail("expected diagnose declaration");
        need('(');
        if (!keyword("const") || !keyword("char")) fail("expected const char");
        need('*'); uint64_t ignored = ident(); need(')'); need(';');
        if (!token_len(ignored) && error) return;
        imports = true;
        diagnostic_declared = true;
        return;
    }
    if (!nfunc && keyword("enum")) {
        enumeration();
        return;
    }
    if (!nfunc && keyword("struct")) {
        record_type();
        return;
    }
    bool local = keyword("static");
    if (local && keyword("struct")) {
        record_array();
        return;
    }
    if (local) {
        unsigned start = pos;
        unsigned saved_line = line;
        unsigned global_type = NIL;
        if (keyword("const")) {
            if (keyword("struct")) {
                uint64_t record = ident();
                if (lookup(record, special_names+TAG, 1) >= 0) global_type = RECORD;
                else if (lookup(record, special_names+TAG2, 1) >= 0) global_type = RECORD2;
                else fail("unknown global record pointer");
                need('*');
            } else if (keyword("char")) {
                need('*');
                global_type = CHARS;
            }
        } else if (signed_wide_type && keyword("int64_t")) global_type = LONG;
        if (global_type != NIL) {
            uint64_t id = ident();
            if (take(';')) {
                define_global(id, global_type);
                return;
            }
        }
        pos = start;
        line = saved_line;
    }
    bool qualified = local && keyword("const");
    if (qualified && !keyword("char")) {
        byte_array(false);
        return;
    }
    if (local && !qualified) {
        unsigned start = pos;
        unsigned saved_line = line;
        if (wide_type && keyword("uint64_t")) {
            uint64_t ignored = ident();
            if (!token_len(ignored) && error) return;
            if (peek() == '[') {
                pos = start;
                line = saved_line;
                wide_array();
                return;
            }
        }
        pos = start;
        line = saved_line;
        if (byte_type && keyword("uint8_t")) {
            pos = start;
            line = saved_line;
            byte_array(true);
            return;
        }
        pos = start;
        line = saved_line;
        if (keyword("unsigned")) {
            uint64_t id = ident();
            if (take(';')) {
                define_global(id, UINT);
                return;
            }
        }
        pos = start;
        line = saved_line;
    }
    if (qualified) need('*');
    bool signed_result = signed_wide_type && keyword("int64_t");
    bool word_result = !signed_result && signed_word_type && keyword("int32_t");
    unsigned result = LONG;
    if (qualified) result = CHARS;
    else if (signed_result) result = LONG;
    else if (word_result) result = INT;
    else if (keyword("unsigned")) result = UINT;
    else if (keyword("bool")) result = BOOL;
    else if (wide_type && keyword("uint64_t")) result = U64;
    else if (keyword("void")) result = NIL;
    if (result == LONG && !signed_result && !keyword("long")) {
        fail("expected long or unsigned function");
        return;
    }
    uint64_t name = ident();
    long prior = lookup(name, funcs, nfunc);
    if ((prior < 0 && nfunc == 128) || global_name(name) ||
        (prior >= 0 && signature_defined(prior))) {
        fail("duplicate function or function limit");
        return;
    }
    need('(');
    unsigned function = prior < 0 ? nfunc : (unsigned)prior;
    if (prior < 0) {
        signature_start(function, result);
        funcs[nfunc] = name;
        nfunc += 1;
    } else if (signature_result(function) != result) fail("prototype result mismatch");
    live = 0;
    slots = 0;
    nlocal = 0;
    unsigned arguments = 0;
    bool parameters = !keyword("void");
    while (parameters) {
        if (arguments == 3) {
            fail("at most three parameters");
            return;
        }
        bool signed_param = signed_wide_type && keyword("int64_t");
        bool word_param = !signed_param && signed_word_type && keyword("int32_t");
        unsigned type = LONG;
        if (signed_param) type = LONG;
        else if (word_param) type = INT;
        else if (keyword("bool")) type = BOOL;
        else if (keyword("const")) {
            if (keyword("struct")) {
                uint64_t record = ident();
                if (lookup(record, special_names+TAG, 1) >= 0) type = RECORD;
                else if (lookup(record, special_names+TAG2, 1) >= 0) type = RECORD2;
                else {
                    fail("unknown record parameter");
                    type = RECORD;
                }
                need('*');
            } else type = pointer_type();
        } else if (keyword("unsigned")) type = UINT;
        else if (wide_type && keyword("uint64_t")) {
            type = take('*') ? U64PTR : U64;
        }
        if (type == LONG && !signed_param && !keyword("long")) {
            fail("expected parameter type");
            return;
        }
        if (prior < 0) signature_add(function, arguments, type);
        else if (arguments >= signature_count(function) ||
                 signature_arg(function, arguments) != type)
            fail("prototype parameter mismatch");
        arguments += 1;
        define(ident(), type);
        parameters = take(',');
    }
    need(')');
    if (prior < 0) signature_finish(function, arguments);
    else if (arguments != signature_count(function)) fail("prototype parameter mismatch");
    bool write = named(name, "write_byte") || named(name, "write_log_byte");
    if (write || named(name, "read_byte") || named(name, "have_input") ||
        named(name, "have_output") || named(name, "have_log")) {
        if (local || result != LONG || signature_count(function) != (unsigned)write ||
            (write && signature_arg(function, 0) != LONG)) fail("wrong stream prototype");
        need(';');
        imports = true;
        signature_define(function);
        return;
    }
    if (take(';')) return;
    signature_define(function);
    current_function = function;
    if (named(name, "stream_main") || named(name, "program_main")) {
        if (local || result != LONG || signature_count(function) ||
            stream_entry || ordinary_entry) fail("expected one entry with no arguments");
        stream_entry = named(name, "stream_main");
        ordinary_entry = !stream_entry;
    }
    if (!local) {
        emit(".globl "); symbol(name); emit("\n");
    }
    symbol(name);
    emit(":\n pushq %rbp\n movq %rsp, %rbp\n");
    unsigned prologue = used;
    emit(" subq $9999, %rsp\n");
    unsigned function_body = used;
    if (signature_count(function)) emit(" movq %rdi, -8(%rbp)\n");
    if (signature_count(function) >= 2) emit(" movq %rsi, -16(%rbp)\n");
    if (signature_count(function) == 3) emit(" movq %rdx, -24(%rbp)\n");
    need('{'); statements(4294967295u); need('}');
    if (error) return;
    unsigned size = (slots*8 + 15) & 4294967280u;
    unsigned stop = used;
    used = prologue;
    if (size) {
        emit(" subq $"); number(size, false); emit(", %rsp\n");
    }
    if (used > function_body || live) {
        fail("invalid frame");
        return;
    }
    while (function_body < stop) {
        arena[used] = arena[function_body];
        used += 1;
        function_body += 1;
    }
}

static void grant(unsigned role, unsigned slot_number) {
    emit(".Lrole"); number(role, false); emit(":\n");
    emit(" movl 8(%rdi), %eax\n cmpq $");
    number(role == 1 ? 1 : 2, false);
    emit(", %rax\n jne .Lbad\n movl 12(%rdi), %eax\n cmpq $");
    number(role == 1 ? 65792 : 524544, false);
    emit(", %rax\n jne .Lbad\n movq "); number(slot_number, false);
    emit("(%rsp), %rax\n testq %rax, %rax\n jne .Lbad\n movq %rdx, ");
    number(slot_number, false); emit("(%rsp)\n jmp .Lnext\n");
}
static void runtime(void) {
    emit(".globl program_main\nprogram_main:\n"
         " pushq %rbx\n subq $32, %rsp\n movq %rsp, %rbx\n"
         " movq $0, %rax\n movq %rax, (%rsp)\n movq %rax, 8(%rsp)\n movq %rax, 16(%rsp)\n"
         " cmpq $48, %rsi\n jb .Lbad\n"
         " movl (%rdi), %eax\n cmpq $1347175501, %rax\n jne .Lbad\n"
         " movl 4(%rdi), %eax\n cmpq $3145729, %rax\n jne .Lbad\n"
         " movl 8(%rdi), %eax\n cmpq %rsi, %rax\n jne .Lbad\n"
         " movl 12(%rdi), %eax\n testq %rax, %rax\n jne .Lbad\n"
         " movl 36(%rdi), %eax\n testq %rax, %rax\n jne .Lbad\n"
         " movl 40(%rdi), %eax\n testq %rax, %rax\n jne .Lbad\n"
         " movl 44(%rdi), %eax\n testq %rax, %rax\n jne .Lbad\n"
         " movl 32(%rdi), %ecx\n cmpq $3, %rcx\n ja .Lbad\n"
         " movq $16, %rax\n imulq %rcx, %rax\n addq $48, %rax\n cmpq %rsi, %rax\n jne .Lbad\n"
         " addq $48, %rdi\n"
         ".Lgrant:\n testq %rcx, %rcx\n je .Lstart\n"
         " movl 4(%rdi), %eax\n testq %rax, %rax\n je .Lbad\n movq %rax, %rdx\n"
         " movq (%rsp), %rax\n cmpq %rdx, %rax\n je .Lbad\n"
         " movq 8(%rsp), %rax\n cmpq %rdx, %rax\n je .Lbad\n"
         " movq 16(%rsp), %rax\n cmpq %rdx, %rax\n je .Lbad\n"
         " movl (%rdi), %eax\n cmpq $1, %rax\n je .Lrole1\n"
         " cmpq $2, %rax\n je .Lrole2\n cmpq $3, %rax\n je .Lrole3\n jmp .Lbad\n");
    grant(1, 0); grant(2, 8); grant(3, 16);
    emit(".Lnext:\n addq $16, %rdi\n subq $1, %rcx\n jmp .Lgrant\n"
         ".Lstart:\n call stream_main\n jmp .Ldone\n"
         ".Lbad:\n movq $1, %rax\n"
         ".Ldone:\n addq $32, %rsp\n popq %rbx\n retq\n"
         "have_input:\n movq (%rbx), %rax\n retq\n"
         "have_output:\n movq 8(%rbx), %rax\n retq\n"
         "have_log:\n movq 16(%rbx), %rax\n retq\n");
    emit("read_byte:\n movq (%rbx), %rcx\n testq %rcx, %rcx\n je .Lread_error\n"
         " movq $3, %rax\n movq $0, %rdx\n movq $1, %r8\n int $129\n movq %r8, %rcx\n"
         " cmpq $3, %rax\n je .Leof\n testq %rax, %rax\n jne .Lread_error\n"
         " cmpq $1, %rcx\n jne .Lread_error\n cmpq $255, %rdx\n ja .Lread_error\n"
         " movq %rdx, %rax\n retq\n"
         ".Leof:\n testq %rcx, %rcx\n jne .Lread_error\n movq $-1, %rax\n retq\n"
         ".Lread_error:\n movq $-2, %rax\n retq\n");
    emit("write_byte:\n movq 8(%rbx), %rcx\n jmp .Lwrite\n"
         "write_log_byte:\n"
         ".Ldiagnose:\n movq 16(%rbx), %rcx\n"
         ".Lwrite:\n testq %rcx, %rcx\n je .Lwrite_error\n"
         " cmpq $255, %rdi\n ja .Lwrite_error\n"
         " movq $2, %rax\n movq %rdi, %rdx\n movq $1, %r8\n int $129\n movq %r8, %rcx\n"
         " cmpq $2, %rax\n je .Lfull\n testq %rax, %rax\n jne .Lwrite_error\n"
         " cmpq $1, %rcx\n jne .Lwrite_error\n retq\n"
         ".Lfull:\n testq %rcx, %rcx\n jne .Lwrite_error\n retq\n"
         ".Lwrite_error:\n movq $1, %rax\n retq\n");
}

long stream_main(void) {
    line = 1;
    if (!have_input() || !have_output() || !have_log()) return 2;
    bool reading = true;
    while (!error && reading) {
        long c = read_byte();
        if (c == -1) reading = false;
        else if (c < 0) fail("read failed");
        else if (!c) fail("zero byte in source");
        else emit_byte((unsigned)c);
    }
    end = used;
    if (!error) check_lines();
    emit(".text\n");
    while (peek()) {
        declaration();
    }
    if (stream_entry) runtime();
    else if (imports || !ordinary_entry) fail("missing entry or stream_main required");
    if (!error && !send(2, arena+end, used-end)) fail("output full");
    if (error) {
        log_text("error at line "); number(line, true); log_text(", byte ");
        number(pos, true); log_text(" - "); log_text(error); log_text("\r\n");
    }
    log_text("arena="); number(used, true); log_text(" stack_sample=0\r\n");
    return log_lost ? 2 : error ? 1 : 0;
}
