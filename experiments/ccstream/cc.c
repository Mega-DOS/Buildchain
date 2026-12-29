// experiments/ccstream/cc.c | Translate a bounded C dialect to one Stage 0 AS input.
// Derived from experiments/cc65/cc.c. See README.md for supported source and ABI.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
#include "streams.h"

enum { SPACE = 128 * 1024, STACK = 256 * 1024 };
struct name { unsigned at, len; };
static char arena[SPACE]; // source followed by staged assembly, monotonically allocated
static unsigned end, pos, used, nlocal, nfunc, labels, depth;
static unsigned line = 1;
static struct name locals[32], funcs[32];
enum type { BOOL, INT, UINT, LONG, U64, BYTES, OPAQUE, CHARS, RECORD, NIL };
static unsigned live, slots;
static struct name constants[32], fields[16], tag, table, pointers;
static unsigned values[32], nconstant, nfield, chars, prefix, stride, rows, npointers;
static bool byte_type, wide_type;
struct byte_object { struct name name; unsigned extent; bool writable; };
static struct byte_object byte_objects[8];
static unsigned nbyte_object;
static struct name scalar;
struct signature { enum type result, args[3]; unsigned count; };
static struct signature signatures[32];
static enum type types[32];
static const char *error;
#if !__STDC_HOSTED__
static uintptr_t top;
#endif
static uintptr_t sampled;
static bool stream_entry, ordinary_entry, imports, diagnostic_declared, log_lost;
static uint32_t log_handle;

static void fail(const char *s) { if (!error) error = s; }

static bool write_bytes(uint32_t h, const char *s, unsigned n) {
    while (n) {
        unsigned k = n > 8 ? 8 : n;
        uint64_t packet = 0;
        for (unsigned i = 0; i < k; ++i) packet |= (uint64_t)(uint8_t)s[i] << (8 * i);
        struct transfer t = raw(RAW_WRITE, h, packet, k);
        if (t.status != OK || t.count != k) return false;
        s += k;
        n -= k;
    }
    return true;
}
static void log_text(const char *s) {
    unsigned n = 0;
    while (s[n]) ++n;
    if (!log_lost && !write_bytes(log_handle, s, n)) log_lost = true;
}
static void emit_byte(char c) {
    if (error) return;
    if (used == SPACE) fail("arena exhausted");
    else arena[used++] = c;
}
static void emit(const char *s) { while (*s) emit_byte(*s++); }
static void number(unsigned x, bool log) {
    char buf[11] = {};
    unsigned i = sizeof buf - 1;
    do { buf[--i] = '0' + x % 10; x /= 10; } while (x);
    if (log) log_text(buf + i);
    else while (i < sizeof buf - 1) emit_byte(buf[i++]);
}
static bool enter(void) {
#if !__STDC_HOSTED__
    uintptr_t sp;
    __asm__ volatile("movq %%rsp, %0" : "=r"(sp));
    if (top - sp > sampled) sampled = top - sp;
#endif
    if (++depth > 64) fail("nesting limit");
    return !error;
}
static bool digit(char c) { return c >= '0' && c <= '9'; }
static bool letter(char c) {
    return c == '_' || (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z');
}
// C removes a backslash-newline before it recognizes comments. Reject
// continuations, including one hidden at the end of a // comment. Accept
// LF and CRLF so the lexer and line counter agree on physical boundaries.
static void check_lines(void) {
    unsigned first = 0;
    for (pos = 0; pos < end; ++pos) {
        if (arena[pos] == '\r' && (pos + 1 == end || arena[pos+1] != '\n')) {
            fail("bare carriage return");
            return;
        }
        if (arena[pos] == '\n') {
            unsigned at = pos;
            while (at > first && (arena[at-1] == '\r' || arena[at-1] == ' ' ||
                                  arena[at-1] == '\t')) --at;
            if (at > first && arena[at-1] == '\\') {
                fail("line continuation unsupported");
                return;
            }
            first = pos + 1;
            ++line;
        }
    }
    pos = 0;
    line = 1;
}
static char skip_space(void) {
    while (!error && pos < end) {
        char c = arena[pos];
        if (c == '/' && pos + 1 < end && arena[pos+1] == '/') {
            while (pos < end && arena[pos] != '\n') ++pos;
            continue;
        }
        if (c == '/' && pos + 1 < end && arena[pos+1] == '*') {
            pos += 2;
            while (pos + 1 < end && !(arena[pos] == '*' && arena[pos+1] == '/')) {
                if (arena[pos++] == '\n') ++line;
            }
            if (pos + 1 >= end) { fail("unterminated comment"); return 0; }
            pos += 2;
            continue;
        }
        if (c == '\n') ++line;
        else if (c != ' ' && c != '\r' && c != '\t') return c;
        ++pos;
    }
    return 0;
}
static char peek(void) {
    char c = skip_space();
    if ((c == '+' || c == '-') && pos+1 < end && arena[pos+1] == c) {
        fail("increment or decrement unsupported");
        return 0;
    }
    return c;
}
static bool take(char c) {
    if (peek() != c) return false;
    ++pos;
    return true;
}
static void need(char c) {
    if (!take(c)) fail(c == ';' ? "expected ';'" : "missing punctuation");
}
static bool keyword(const char *word) {
    peek();
    if (error) return false;
    unsigned i = pos;
    while (*word) if (i == end || arena[i++] != *word++) return false;
    if (i < end && (letter(arena[i]) || digit(arena[i]))) return false;
    pos = i;
    return true;
}
static bool named(struct name id, const char *s) {
    unsigned i = 0;
    while (i < id.len && s[i] && arena[id.at+i] == s[i]) ++i;
    return i == id.len && !s[i];
}
static struct name ident(void) {
    if (!letter(peek())) fail("expected identifier");
    unsigned start = pos;
    while (pos < end && (letter(arena[pos]) || digit(arena[pos]))) ++pos;
    struct name id = {start, pos - start};
    if (id.len > 127) fail("identifier too long");
    static const char reserved[][16] = {
        "auto", "bool", "break", "case", "char", "const", "constexpr", "continue",
        "default", "do", "double", "else", "enum", "extern", "false", "float", "for",
        "goto", "if", "inline", "int", "long", "nullptr", "register", "restrict", "return",
        "short", "signed", "sizeof", "static", "static_assert", "struct", "switch",
        "thread_local", "true", "typedef", "typeof", "typeof_unqual", "union", "unsigned",
        "void", "volatile", "while", "alignas", "alignof", "diagnose"
    };
    if ((byte_type && named(id, "uint8_t")) || (wide_type && named(id, "uint64_t")))
        fail("type name as identifier");
    if (id.len && arena[start] == '_') fail("leading underscore unsupported");
    for (unsigned i = 0; i < sizeof reserved / sizeof *reserved; ++i)
        if (named(id, reserved[i])) fail("reserved name");
    return id;
}
static int lookup(struct name id, const struct name *names, unsigned n) {
    for (unsigned i = 0; i < n; ++i) {
        if (names[i].len != id.len) continue;
        unsigned k = 0;
        while (k < id.len && arena[id.at+k] == arena[names[i].at+k]) ++k;
        if (k == id.len) return (int)i;
    }
    return -1;
}
static void symbol(struct name id) {
    for (unsigned i = 0; i < id.len; ++i) emit_byte(arena[id.at+i]);
}
static void slot(int i) {
    if (i < 0) { fail("undeclared local"); return; }
    emit("-"); number(8u * (i+1), false); emit("(%rbp)");
}
static bool global_name(struct name id) {
    for (unsigned i = 0; i < nbyte_object; ++i)
        if (lookup(id, &byte_objects[i].name, 1) >= 0) return true;
    return lookup(id, &scalar, 1) >= 0 || lookup(id, &table, 1) >= 0 ||
           lookup(id, &pointers, 1) >= 0 || lookup(id, constants, nconstant) >= 0;
}
static int byte_object(struct name id) {
    for (unsigned i = 0; i < nbyte_object; ++i)
        if (lookup(id, &byte_objects[i].name, 1) >= 0) return (int)i;
    return -1;
}
static void define(struct name id, enum type type) {
    if (nlocal == 32 || global_name(id) ||
        lookup(id, locals, nlocal) >= 0 || lookup(id, funcs, nfunc) >= 0)
        fail("duplicate name, shadowing, or local limit");
    else {
        types[nlocal] = type;
        locals[nlocal++] = id;
        if (nlocal > slots) slots = nlocal;
    }
}

// Keep unsigned values zero-extended after every conversion or operation.
// The low 32 bits implement arithmetic modulo 2^32. Signed inputs and
// expressions still require the caller to avoid signed overflow.
static void convert(enum type type) {
    if (type == BOOL) emit(" testq %rax, %rax\n setne %al\n movzbq %al, %rax\n");
    if (type == UINT) emit(" movl %eax, %eax\n");
}
static enum type expr(unsigned min);
// Reuse temporary slots as soon as their expression finishes. No
// declaration can intervene between saving a value and restoring it.
static void save_value(void) {
    emit(" movq %rax, "); slot(nlocal + live++); emit("\n");
    if (nlocal + live > slots) slots = nlocal + live;
}
static void restore(const char *reg) {
    emit(" movq "); slot(nlocal + --live); emit(", "); emit(reg); emit("\n");
}
static void assign(enum type dst, enum type src) {
    if (src == NIL && dst >= BYTES) return;
    if (dst != src && (src >= BYTES || dst >= BYTES) &&
        !(dst == OPAQUE && src >= BYTES) && !(src == OPAQUE && dst == BYTES))
        fail("incompatible pointer");
    convert(dst);
}
static enum type call(struct name id) {
    int i = lookup(id, funcs, nfunc);
    if (i < 0) { fail("unknown function"); return INT; }
    struct signature *fn = &signatures[i];
    for (unsigned k = 0; k < fn->count; ++k) {
        if (k) { save_value(); need(','); }
        assign(fn->args[k], expr(1));
    }
    if (fn->count == 3) {
        emit(" movq %rax, %rdx\n");
        restore("%rsi"); restore("%rdi");
    } else if (fn->count == 2) {
        emit(" movq %rax, %rsi\n");
        restore("%rdi");
    } else if (fn->count) emit(" movq %rax, %rdi\n");
    need(')'); emit(" call "); symbol(id); emit("\n");
    convert(fn->result);
    return fn->result;
}
static unsigned decimal(void) {
    if (!digit(peek())) { fail("expected decimal constant"); return 0; }
    unsigned value = 0, start = pos;
    while (pos < end && digit(arena[pos])) {
        if (value > 99999999 || (pos != start && arena[start] == '0')) {
            fail("expected small decimal constant"); return 0;
        }
        value = value * 10 + arena[pos++] - '0';
    }
    return value;
}
// File-scope bounds and designators need nonnegative integer constants.
// Keep the grammar separate from runtime expressions and check each step.
static unsigned term(void) {
    if (letter(peek())) {
        int i = lookup(ident(), constants, nconstant);
        if (i < 0) { fail("unknown enum constant"); return 0; }
        return values[i];
    }
    if (peek() != '0' || pos+1 >= end || arena[pos+1] != 'x') return decimal();
    pos += 2;
    unsigned value = 0, first = pos;
    while (pos < end) {
        char c = arena[pos];
        if (!digit(c) && (c < 'a' || c > 'f')) break;
        if (pos-first == 8) { fail("hex constant too large"); return 0; }
        value = 16*value + (digit(c) ? c-'0' : c-'a'+10);
        ++pos;
    }
    if (pos == first) fail("expected hex digit");
    return value;
}
static unsigned constant(void) {
    uint64_t sum = 0;
    do {
        uint64_t product = term();
        while (take('*')) {
            product *= term();
            if (product > UINT32_MAX) { fail("constant overflow"); return 0; }
        }
        sum += product;
        if (sum > UINT32_MAX) { fail("constant overflow"); return 0; }
    } while (take('+'));
    return (unsigned)sum;
}
static void enumeration(void) {
    if (letter(peek())) ident();
    need('{');
    unsigned next = 0;
    do {
        struct name name = ident();
        if (nconstant == 32 || global_name(name)) { fail("duplicate or excess constant"); return; }
        if (take('=')) next = constant();
        if (next > INT32_MAX) { fail("enum value out of range"); return; }
        constants[nconstant] = name;
        values[nconstant++] = next++;
    } while (take(','));
    need('}'); need(';');
}

// One record shape: a fixed ASCII name and unsigned 32-bit fields.
// In the x86-64 LP64 model the first integer starts at a multiple of four.
static void record_type(void) {
    if (tag.len) { fail("one record type"); return; }
    tag = ident();
    need('{');
    if (!keyword("char")) fail("expected char array");
    fields[nfield++] = ident();
    need('['); chars = constant(); need(']'); need(';');
    if (!chars || chars > 128) fail("name extent");
    prefix = (chars + 3) & ~3u;
    while (keyword("unsigned")) {
        do {
            struct name member = ident();
            if (nfield == 16 || lookup(member, fields, nfield) >= 0) {
                fail("duplicate or excess field"); return;
            }
            fields[nfield++] = member;
        } while (take(','));
        need(';');
    }
    if (nfield < 2) fail("expected unsigned fields");
    stride = prefix + (nfield-1)*4;
    need('}'); need(';');
}
static void data_byte(unsigned n) { emit(" .byte "); number(n, false); emit("\n"); }
static void record_array(void) {
    if (!tag.len || lookup(ident(), &tag, 1) < 0) { fail("unknown record type"); return; }
    bool pointer = take('*');
    struct name id = ident();
    if (global_name(id) || (pointer ? pointers.len : table.len)) { fail("duplicate array"); return; }
    need('[');
    if (pointer) {
        pointers = id;
        npointers = constant();
        if (!npointers || npointers > 65536) fail("pointer array extent");
        need(']'); need(';');
        emit(".bss\n"); symbol(id); emit(":\n .zero "); number(8*npointers, false); emit("\n.text\n");
        return;
    }
    table = id;
    need(']'); need('='); need('{');
    emit(".data\n"); symbol(id); emit(":\n");
    do {
        need('{'); need('.');
        if (lookup(ident(), fields, nfield) != 0) fail("expected first member");
        need('='); need('"');
        unsigned count = 0;
        while (!error && pos < end && arena[pos] != '"') {
            char c = arena[pos++];
            if (c < ' ' || c > '~' || c == '\\' || ++count >= chars) fail("invalid name literal");
            else data_byte(c);
        }
        need('"'); need(',');
        // Include the local NUL and padding and zero all omitted fields.
        while (!error && count++ < prefix) data_byte(0);
        unsigned attr = constant();
        for (unsigned i = 0; i < 4; ++i) data_byte((attr >> (8*i)) & 255);
        emit(" .zero "); number(stride-prefix-4, false); emit("\n");
        need('}');
        ++rows;
    } while (take(','));
    need('}'); need(';');
    emit(".text\n");
}
static void address(struct name id, unsigned offset) {
    emit(" leaq "); symbol(id); emit("(%rip), %rax\n");
    if (offset) { emit(" addq $"); number(offset, false); emit(", %rax\n"); }
}
static void label(unsigned n) { emit(".L"); number(n, false); }
static void place(unsigned n) { label(n); emit(":\n"); }
static void jump(const char *op, unsigned n) { emit(op); label(n); emit("\n"); }
static void branch_false(unsigned n) {
    emit(" testq %rax, %rax\n");
    jump(" je ", n);
}

// Literal indices are checked here. An unsigned local keeps the source
// program's own range check, including the short circuit before a lookup.
static void indexed_address(bool pointer) {
    struct name id = pointer ? pointers : table;
    unsigned width = pointer ? 8 : stride;
    need('[');
    unsigned start = pos, saved_line = line;
    int local = letter(peek()) ? lookup(ident(), locals, nlocal) : -1;
    if (local >= 0) {
        if (types[local] != UINT) fail("expected unsigned index");
        address(id, 0);
        emit(" movq $"); number(width, false); emit(", %rcx\n movq ");
        slot(local); emit(", %rdx\n imulq %rdx, %rcx\n addq %rcx, %rax\n");
    } else {
        pos = start; line = saved_line;
        unsigned i = constant();
        if (i >= (pointer ? npointers : rows)) fail("index out of range");
        address(id, width*i);
    }
    need(']');
}

// RAX points at a record. Only the trailing 32-bit fields are writable.
static enum type member(bool store) {
    int field = lookup(ident(), fields, nfield);
    if (field < 0) { fail("unknown field"); return INT; }
    if (!field) {
        if (store) fail("array field is not assignable");
        return CHARS;
    }
    emit(" addq $"); number(prefix + (field-1)*4, false); emit(", %rax\n");
    if (!store) emit(" movl (%rax), %eax\n");
    return UINT;
}
static int hex_value(char c) {
    if (digit(c)) return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}
static unsigned string_byte(void) {
    if (pos == end || arena[pos] == '"') { fail("expected string byte"); return 0; }
    unsigned value = (uint8_t)arena[pos++];
    if (value != '\\') return value;
    if (pos == end) { fail("unterminated escape"); return 0; }
    char c = arena[pos++];
    if (c == 'n') return '\n';
    if (c == 'r') return '\r';
    if (c == 't') return '\t';
    if (c == '\\' || c == '"') return (unsigned)c;
    if (c == 'x') {
        int first = pos < end ? hex_value(arena[pos]) : -1;
        if (first < 0) { fail("expected hex escape"); return 0; }
        value = (unsigned)first;
        ++pos;
        while (pos < end && hex_value(arena[pos]) >= 0) {
            value = 16*value + (unsigned)hex_value(arena[pos++]);
            if (value > 255) fail("byte escape out of range");
        }
        return value;
    }
    if (c >= '0' && c <= '7') {
        value = (unsigned)(c - '0');
        for (unsigned i = 1; i < 3 && pos < end && arena[pos] >= '0' && arena[pos] <= '7'; ++i)
            value = 8*value + (unsigned)(arena[pos++] - '0');
        return value;
    }
    fail("unsupported escape");
    return 0;
}
static enum type literal(void) {
    unsigned id = labels++;
    emit(".rdata\n"); place(id);
    do {
        while (!error && pos < end && arena[pos] != '"') data_byte(string_byte());
        need('"');
    } while (take('"'));
    data_byte(0);
    emit(".text\n leaq "); label(id); emit("(%rip), %rax\n");
    return CHARS;
}
static enum type primary(void) {
    if (take('(')) {
        if (wide_type && keyword("uint64_t")) {
            need(')');
            if (expr(11) >= BYTES) fail("unsupported pointer cast");
            return U64;
        }
        enum type type = expr(1);
        need(')');
        return type;
    }
    if (take('"')) return literal();
    if (keyword("sizeof")) {
        struct name id = ident();
        int object = byte_object(id);
        if (object < 0) { fail("expected byte array after sizeof"); return UINT; }
        emit(" movq $"); number(byte_objects[object].extent, false); emit(", %rax\n");
        return UINT;
    }
    if (keyword("nullptr")) { emit(" movq $0, %rax\n"); return NIL; }
    if (take('!')) {
        expr(11);
        emit(" testq %rax, %rax\n sete %al\n movzbq %al, %rax\n");
        return INT;
    }
    if (take('&')) {
        if (lookup(ident(), &table, 1) < 0) fail("expected record array");
        indexed_address(false);
        return RECORD;
    }
    char c = peek();
    if (take('-') || take('~')) {
        enum type type = expr(11);
        if (type >= BYTES) fail("unsupported unary pointer operation");
        if (type == BOOL) type = INT;
        emit(c == '-' ? " negq %rax\n" : " notq %rax\n");
        convert(type);
        return type;
    }
    if (digit(peek())) {
        unsigned value = term();
        bool wide = keyword("u");
        emit(" movq $"); number(value, false); emit(", %rax\n");
        return wide ? UINT : INT;
    }
    if (keyword("false")) { emit(" movq $0, %rax\n"); return INT; }
    if (keyword("true")) { emit(" movq $1, %rax\n"); return INT; }
    if (letter(peek())) {
        struct name id = ident();
        if (take('(')) return call(id);
        if (lookup(id, &table, 1) >= 0) {
            if (peek() == '[') {
                indexed_address(false);
                if (take('.')) return member(false);
                return RECORD;
            }
            address(id, 0);
            return RECORD;
        }
        if (lookup(id, &pointers, 1) >= 0) {
            indexed_address(true);
            emit(" movq (%rax), %rax\n");
            return RECORD;
        }
        int k = lookup(id, constants, nconstant);
        if (k >= 0) {
            emit(" movq $"); number(values[k], false); emit(", %rax\n");
            return INT;
        }
        int i = lookup(id, locals, nlocal);
        int object = byte_object(id);
        if (take('[')) {
            if (object < 0 && (i < 0 || types[i] != BYTES)) fail("unknown byte array");
            if (expr(1) >= BYTES) fail("expected integer index");
            need(']');
            if (object >= 0) { emit(" leaq "); symbol(id); emit("(%rip), %rcx\n"); }
            else { emit(" movq "); slot(i); emit(", %rcx\n"); }
            emit(" addq %rcx, %rax\n movzbq (%rax), %rax\n");
            return INT; // unsigned char promotes to int before the shift
        }
        if (object >= 0) { address(id, 0); return BYTES; }
        if (lookup(id, &scalar, 1) >= 0) {
            address(id, 0);
            emit(" movl (%rax), %eax\n");
            return UINT;
        }
        if (i < 0) { fail("undeclared local"); return INT; }
        emit(" movq "); slot(i); emit(", %rax\n");
        if (types[i] == RECORD && take('-')) {
            need('>');
            return member(false);
        }
        convert(types[i]);
        return types[i];
    }
    fail("expected expression");
    return INT;
}
// Precedence increases from the conditional expression to multiplication.
// Separate logical operators from bitwise ones before consuming any token.
static unsigned precedence(char c, char next) {
    if (c == '|') return next == '|' ? 2 : 4;
    if (c == '&') return next == '&' ? 3 : 5;
    if ((c == '!' || c == '=') && next == '=') return 6;
    if ((c == '<' || c == '>') && next == c) return 8;
    if (c == '<' || c == '>') return 7;
    if (c == '+' || c == '-') return 9;
    if (c == '*' || c == '/') return 10;
    return 0;
}

static enum type binary(char c, bool inclusive, enum type left, enum type right) {
    bool equality = c == '=' || c == '!';
    if ((left >= BYTES || right >= BYTES) &&
        !(c == '+' && left == BYTES && right < BYTES) &&
        !(equality && left >= BYTES && right >= BYTES &&
          (left == right || left == NIL || right == NIL)))
        fail("unsupported pointer operation");
    enum type result = left > right ? left : right;
    if (result == BOOL) result = INT;
    // Mixed int/unsigned uses the low 32 bits of both operands. Once
    // zero-extended, even UINT_MAX fits a signed 64-bit comparison.
    if (result == UINT && right != UINT) convert(UINT);
    emit(" movq %rax, %rcx\n"); restore("%rax");
    if (result == UINT && left != UINT) convert(UINT);
    if (equality || c == '<' || c == '>') {
        if (!equality && (result == U64 || (inclusive && c == '>')))
            fail("unsupported comparison");
        emit(" cmpq %rcx, %rax\n");
        emit(c == '=' ? " sete" : c == '!' ? " setne" : c == '>' ? " setg" :
             inclusive ? " setle" : " setl");
        emit(" %al\n movzbq %al, %rax\n");
        return INT;
    }
    if (c == '/') {
        if (result != UINT) fail("expected unsigned division");
        emit(" movq $0, %rdx\n divl %ecx\n");
    } else {
        emit(c == '+' ? " addq %rcx, %rax\n" : c == '-' ? " subq %rcx, %rax\n" :
             c == '|' ? " orq %rcx, %rax\n" : c == '&' ? " andq %rcx, %rax\n" :
             " imulq %rcx, %rax\n");
        convert(result);
    }
    return result;
}
static enum type expr(unsigned min) {
    if (!enter()) return INT;
    enum type left = primary();
    while (!error) {
        char c = peek();
        char next = pos+1 < end ? arena[pos+1] : 0;
        unsigned priority = precedence(c, next);
        if (priority < min) break;
        ++pos;
        if (priority <= 3) {
            ++pos;
            unsigned done = labels++;
            convert(BOOL);
            emit(" testq %rax, %rax\n");
            jump(c == '|' ? " jne " : " je ", done);
            expr(priority + 1);
            convert(BOOL);
            place(done);
            left = INT;
            continue;
        }
        if (priority == 8) {
            ++pos;
            if (left >= BYTES) fail("shift of pointer");
            if (digit(peek())) {
                unsigned count = term();
                keyword("u");
                char following = peek();
                if (following == '+' || following == '-' || following == '*' || following == '/' ||
                    count >= (left == LONG || left == U64 ? 64u : 32u))
                    fail("expected in-range literal shift");
                emit(c == '<' ? " shlq $" : " shrq $");
                number(count, false); emit(", %rax\n");
                convert(left);
                continue;
            }
            if (c != '>') fail("expected literal left shift");
            save_value();
            enum type right = expr(priority + 1);
            if (right >= BYTES) fail("pointer shift count");
            emit(" movq %rax, %rcx\n"); restore("%rax");
            emit(c == '<' ? " shlq %cl, %rax\n" : " shrq %cl, %rax\n");
            convert(left);
            continue;
        }
        // A small constant displacement needs no temporary. Leave
        // multiplication to the normal precedence parser (x + 2 * y).
        if ((c == '+' || c == '-') && left < BYTES && digit(peek())) {
            unsigned start = pos, saved_line = line, value = decimal();
            if (peek() != '*' && peek() != '/') {
                emit(c == '+' ? " addq $" : " subq $"); number(value, false); emit(", %rax\n");
                if (left == BOOL) left = INT;
                convert(left);
                continue;
            }
            pos = start; line = saved_line;
        }
        if (next == '=' && (priority == 6 || priority == 7)) ++pos;
        save_value();
        enum type right = expr(priority + 1);
        left = binary(c, next == '=', left, right);
    }
    if (min == 1 && take('?')) {
        unsigned other = labels++, done = labels++;
        branch_false(other);
        left = expr(1);
        need(':');
        jump(" jmp ", done);
        place(other);
        enum type right = expr(1);
        place(done);
        if (left == NIL && right >= BYTES) left = right;
        else if (left != right && !(right == NIL && left >= BYTES)) {
            if (left < BYTES && right < BYTES) left = left > right ? left : right;
            else fail("incompatible conditional arms");
        }
    }
    --depth;
    return left;
}

// A literal diagnostic expands to ordinary calls. No host string table or
// pointer crosses the trap. Stop at the first loss, preserving the exit code
// selected by the C program even if its log is absent or full.
static void diagnostic(void) {
    if (!diagnostic_declared) { fail("undeclared diagnose"); return; }
    unsigned done = labels++;
    need('('); need('"');
    while (!error && pos < end && arena[pos] != '"') {
        char c = arena[pos++];
        if (c == '\\' && pos < end) {
            c = arena[pos++];
            if (c == 'r') c = '\r';
            else if (c == 'n') c = '\n';
            else if (c != '\\' && c != '"') fail("unsupported escape");
        } else if (c < ' ' || c > '~') fail("expected ASCII literal");
        emit(" movq $"); number((unsigned)c, false);
        emit(", %rdi\n call .Ldiagnose\n testq %rax, %rax\n jne "); label(done); emit("\n");
    }
    need('"'); need(')'); need(';');
    label(done); emit(":\n");
}
static enum type pointer_type(void) {
    if (keyword("char")) { need('*'); return CHARS; }
    bool bytes = byte_type && keyword("uint8_t");
    if (!bytes && !keyword("void")) fail("expected byte or void pointer");
    need('*');
    return bytes ? BYTES : OPAQUE;
}
static void return_value(void) {
    assign(signatures[nfunc-1].result, expr(1)); need(';');
    emit(" leave\n retq\n");
}
// Label zero is a valid target when a while loop starts the first function.
static const unsigned no_loop = UINT32_MAX;
static void statements(unsigned resume);
static void local_or_store(void);
static void increment(int i) {
    if (i < 0 || types[i] != UINT) { fail("expected unsigned counter"); return; }
    emit(" movq "); slot(i); emit(", %rax\n addq $1, %rax\n movl %eax, %eax\n movq %rax, ");
    slot(i); emit("\n");
}
static void body(unsigned resume) {
    if (keyword("return")) return_value();
    else if (keyword("continue")) {
        if (resume == no_loop) fail("continue outside loop");
        need(';'); jump(" jmp ", resume);
    } else if (take('{')) { statements(resume); need('}'); }
    else local_or_store();
}
static void conditional(unsigned resume) {
    need('('); expr(1); need(')');
    unsigned done = labels++;
    branch_false(done);
    body(resume);
    if (skip_space() == 'e' && keyword("else")) {
        unsigned after = labels++;
        jump(" jmp ", after);
        place(done);
        body(resume);
        done = after;
    }
    place(done);
}
// The increment has its own target so continue cannot skip the update.
static void counted_loop(void) {
    need('(');
    if (!keyword("unsigned")) fail("expected unsigned counter");
    struct name name = ident();
    unsigned index = nlocal, start = labels++, step = labels++, done = labels++;
    need('='); assign(UINT, expr(1)); need(';');
    define(name, UINT);
    emit(" movq %rax, "); slot(index); emit("\n");
    place(start);
    expr(1); need(';');
    branch_false(done);
    if (skip_space() != '+' || pos+1 >= end || arena[pos+1] != '+') fail("expected ++");
    else pos += 2;
    if (lookup(ident(), &name, 1) < 0) fail("wrong counter");
    need(')');
    if (keyword("if")) conditional(step);
    else if (take('{')) { statements(step); need('}'); }
    else local_or_store();
    place(step);
    increment(index);
    jump(" jmp ", start);
    place(done);
    nlocal = index;
}
static bool prefix_increment(void) {
    if (skip_space() != '+' || pos+1 >= end || arena[pos+1] != '+') return false;
    pos += 2;
    increment(lookup(ident(), locals, nlocal));
    need(';');
    return true;
}
static void while_loop(void) {
    unsigned start = labels++, done = labels++;
    place(start);
    need('('); expr(1); need(')');
    branch_false(done);
    if (!prefix_increment()) { need('{'); statements(start); need('}'); }
    jump(" jmp ", start);
    place(done);
}

// A record pointer can also initialize an indexed pointer slot. Keep
// the destination address live across evaluation of the right side.
static enum type record_initializer(void) {
    if (!pointers.len || !letter(peek())) return expr(1);
    if (keyword("nullptr")) { emit(" movq $0, %rax\n"); return NIL; }
    unsigned start = pos, saved_line = line;
    if (lookup(ident(), &pointers, 1) >= 0) {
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
    pos = start; line = saved_line;
    return expr(1);
}
static void byte_array(bool writable);
static void local_or_store(void) {
    if (keyword("static")) {
        bool writable = !keyword("const");
        byte_array(writable);
        return;
    }
    enum type type = INT; // No plain int declarations in this dialect.
    if (keyword("unsigned")) type = UINT;
    else if (keyword("long")) type = LONG;
    else if (keyword("const")) type = pointer_type();
    else if (keyword("struct")) {
        if (lookup(ident(), &tag, 1) < 0) fail("unknown record type");
        need('*');
        type = RECORD;
    }
    if (type != INT) {
        do {
            struct name id = ident();
            need('=');
            assign(type, type == RECORD ? record_initializer() : expr(1));
            define(id, type);
            emit(" movq %rax, "); slot(nlocal-1); emit("\n");
        } while (type == UINT && take(','));
    } else {
        unsigned start = pos, saved_line = line;
        struct name id = ident();
        int object = byte_object(id);
        if (object >= 0 && take('[')) {
            if (!byte_objects[object].writable) fail("read-only byte array");
            if (expr(1) >= BYTES) fail("expected integer index");
            need(']');
            emit(" leaq "); symbol(id); emit("(%rip), %rcx\n addq %rax, %rcx\n movq %rcx, %rax\n");
            save_value();
            need('=');
            if (expr(1) >= BYTES) fail("expected byte value");
            restore("%rcx");
            emit(" movb %al, (%rcx)\n");
            need(';');
            return;
        }
        if (lookup(id, &scalar, 1) >= 0) {
            bool add = take('+');
            need('=');
            assign(UINT, expr(1));
            if (add) {
                emit(" leaq "); symbol(id); emit("(%rip), %rcx\n movl (%rcx), %ecx\n addq %rcx, %rax\n");
                convert(UINT);
            }
            emit(" movq %rax, %rcx\n leaq "); symbol(id);
            emit("(%rip), %rax\n movl %ecx, (%rax)\n");
            need(';');
            return;
        }
        if (lookup(id, funcs, nfunc) >= 0 && peek() == '(') {
            pos = start; line = saved_line;
            if (expr(1) != NIL) fail("expected void call");
            need(';');
            return;
        }
        int i = lookup(id, locals, nlocal);
        if (i < 0) { fail("undeclared local"); return; }
        if (types[i] == RECORD && take('-')) {
            need('>');
            emit(" movq "); slot(i); emit(", %rax\n");
            member(true);
            need('=');
            save_value();
            assign(UINT, expr(1));
            restore("%rcx");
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
            break;
        }
        if (keyword("for")) counted_loop();
        else if (keyword("if")) conditional(resume);
        else if (keyword("while")) while_loop();
        else if (keyword("diagnose")) diagnostic();
        else local_or_store();
    }
    nlocal = base;
    if (depth == 1 && !returned) {
        if (signatures[nfunc-1].result == NIL) emit(" leave\n retq\n");
        else fail("expected final return");
    }
    --depth;
}
// Byte objects cover staged input, layout's local constant tables and its
// writable output image. Initializers determine an omitted extent.
static void byte_array(bool writable) {
    if (!byte_type || !keyword("uint8_t")) { fail("expected byte array"); return; }
    if (nbyte_object == sizeof byte_objects / sizeof *byte_objects) {
        fail("byte object limit"); return;
    }
    struct name name = ident();
    if (global_name(name)) fail("duplicate array");
    if (lookup(name, funcs, nfunc) >= 0) fail("duplicate name");
    need('[');
    unsigned extent = peek() == ']' ? 0 : constant();
    need(']');
    struct byte_object *object = &byte_objects[nbyte_object++];
    *object = (struct byte_object){name, extent, writable};
    if (!take('=')) {
        if (!writable || !extent) fail("expected initialized or sized byte array");
        need(';');
        emit(".bss\n"); symbol(name); emit(":\n .zero "); number(extent, false); emit("\n.text\n");
        return;
    }
    if (writable) fail("writable byte initializer unsupported");
    emit(".rdata\n"); symbol(name); emit(":\n");
    unsigned count = 0;
    if (take('{')) {
        do {
            unsigned value = term();
            keyword("u");
            if (value > 255) fail("byte out of range");
            data_byte(value);
            ++count;
        } while (take(','));
        need('}');
    } else {
        if (!take('"')) fail("expected byte initializer");
        do {
            while (!error && pos < end && arena[pos] != '"') {
                data_byte(string_byte());
                ++count;
            }
            need('"');
        } while (take('"'));
        data_byte(0);
        ++count;
    }
    if (extent && extent != count) fail("byte array extent mismatch");
    object->extent = count;
    need(';');
    emit(".text\n");
}
static void declaration(void) {
    if (keyword("typedef")) {
        if (nfunc || nbyte_object || !keyword("unsigned")) fail("expected leading unsigned typedef");
        if (!byte_type && keyword("char")) {
            if (!keyword("uint8_t")) fail("expected uint8_t");
            byte_type = true;
        } else if (!wide_type && keyword("long")) {
            if (!keyword("uint64_t")) fail("expected uint64_t");
            wide_type = true;
        } else fail("unsupported typedef");
        need(';');
        return;
    }
    if (keyword("void")) {
        if (!keyword("diagnose") || diagnostic_declared) fail("expected diagnose declaration");
        need('(');
        if (!keyword("const") || !keyword("char")) fail("expected const char");
        need('*'); ident(); need(')'); need(';');
        imports = diagnostic_declared = true;
        return;
    }
    if (!nfunc && keyword("enum")) { enumeration(); return; }
    if (!nfunc && keyword("struct")) { record_type(); return; }
    bool local = keyword("static");
    if (local && !nfunc && keyword("struct")) { record_array(); return; }
    bool qualified = local && keyword("const");
    if (qualified && !keyword("char")) { byte_array(false); return; }
    if (local && !qualified && !nfunc) {
        unsigned start = pos, saved_line = line;
        if (byte_type && keyword("uint8_t")) {
            pos = start; line = saved_line;
            byte_array(true);
            return;
        }
        pos = start; line = saved_line;
        if (keyword("unsigned")) {
            struct name id = ident();
            if (take(';')) {
                if (scalar.len || global_name(id)) fail("duplicate scalar");
                scalar = id;
                emit(".bss\n"); symbol(id); emit(":\n .zero 4\n.text\n");
                return;
            }
        }
        pos = start; line = saved_line;
    }
    if (qualified) need('*');
    enum type result = qualified ? CHARS : keyword("unsigned") ? UINT : keyword("bool") ? BOOL :
                       wide_type && keyword("uint64_t") ? U64 : keyword("void") ? NIL : LONG;
    if (result == LONG && !keyword("long")) { fail("expected long or unsigned function"); return; }
    struct name name = ident();
    if (nfunc == 32 || global_name(name) || lookup(name, funcs, nfunc) >= 0) {
        fail("duplicate function or function limit"); return;
    }
    need('(');
    struct signature *fn = &signatures[nfunc];
    fn->result = result;
    funcs[nfunc++] = name;
    live = slots = nlocal = 0;
    if (!keyword("void")) {
        do {
            if (fn->count == 3) { fail("at most three parameters"); return; }
            enum type type = keyword("const") ? pointer_type() : keyword("unsigned") ? UINT :
                             wide_type && keyword("uint64_t") ? U64 : LONG;
            if (type == LONG && !keyword("long")) { fail("expected parameter type"); return; }
            fn->args[fn->count++] = type;
            define(ident(), type);
        } while (take(','));
    }
    need(')');
    bool write = named(name, "write_byte");
    if (write || named(name, "read_byte") || named(name, "have_input") || named(name, "have_output")) {
        if (local || result != LONG || fn->count != (unsigned)write ||
            (write && fn->args[0] != LONG)) fail("wrong stream prototype");
        need(';');
        imports = true;
        return;
    }
    if (named(name, "stream_main") || named(name, "program_main")) {
        if (local || result != LONG || fn->count || stream_entry || ordinary_entry) fail("expected one entry with no arguments");
        stream_entry = named(name, "stream_main");
        ordinary_entry = !stream_entry;
    }
    if (!local) { emit(".globl "); symbol(name); emit("\n"); }
    symbol(name);
    emit(":\n pushq %rbp\n movq %rsp, %rbp\n");
    unsigned prologue = used;
    emit(" subq $9999, %rsp\n");
    unsigned body = used;
    if (fn->count) emit(" movq %rdi, -8(%rbp)\n");
    if (fn->count >= 2) emit(" movq %rsi, -16(%rbp)\n");
    if (fn->count == 3) emit(" movq %rdx, -24(%rbp)\n");
    need('{'); statements(no_loop); need('}');
    if (error) return;
    // No more than 32 locals plus 64 levels with two pending arguments
    // per call. Keep the reservation wide enough even at that limit.
    unsigned size = (slots*8 + 15) & ~15u;
    unsigned stop = used;
    used = prologue;
    if (size) { emit(" subq $"); number(size, false); emit(", %rsp\n"); }
    if (used > body || live) { fail("invalid frame"); return; }
    while (body < stop) arena[used++] = arena[body++];
}

// Assemble the runtime in the same translation unit as the user's code.
// Record reads use the Stage 0 little-endian MDLP layout from streams.h.
// RBX points at three private stack slots throughout stream_main. Generated
// C functions never change that callee-saved register. Restore it on exit.
static void grant(unsigned role, unsigned slot) {
    emit(".Lrole"); number(role, false); emit(":\n");
    emit(" movl 8(%rdi), %eax\n cmpq $"); number(role == 1 ? 1 : 2, false);
    emit(", %rax\n jne .Lbad\n movl 12(%rdi), %eax\n cmpq $");
    number(role == 1 ? 0x00010100 : 0x00080100, false);
    emit(", %rax\n jne .Lbad\n movq "); number(slot, false);
    emit("(%rsp), %rax\n testq %rax, %rax\n jne .Lbad\n movq %rdx, ");
    number(slot, false); emit("(%rsp)\n jmp .Lnext\n");
}
static void runtime(void) {
    // At entry RDI points to MDLP, RSI holds its supplied length and the
    // caller's return address is on the stack. Prove the full array extent
    // before walking any entries. Require distinct roles and handles so
    // an aliased output and log cannot silently mix data and diagnostics.
    emit(".globl program_main\nprogram_main:\n"
         " pushq %rbx\n subq $32, %rsp\n movq %rsp, %rbx\n"
         " movq $0, %rax\n movq %rax, (%rsp)\n movq %rax, 8(%rsp)\n movq %rax, 16(%rsp)\n"
         " cmpq $48, %rsi\n jb .Lbad\n"
         " movl (%rdi), %eax\n cmpq $1347175501, %rax\n jne .Lbad\n"  // MDLP
         " movl 4(%rdi), %eax\n cmpq $3145729, %rax\n jne .Lbad\n" // version 1, header 48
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
         "have_output:\n movq 8(%rbx), %rax\n retq\n");

    // Request one byte per trap. Core returns the actual count in R8 and
    // status in RAX. An EOF is distinct from every possible byte in RDX.
    emit("read_byte:\n movq (%rbx), %rcx\n testq %rcx, %rcx\n je .Lread_error\n"
         " movq $3, %rax\n movq $0, %rdx\n movq $1, %r8\n int $129\n movq %r8, %rcx\n"
         " cmpq $3, %rax\n je .Leof\n testq %rax, %rax\n jne .Lread_error\n"
         " cmpq $1, %rcx\n jne .Lread_error\n cmpq $255, %rdx\n ja .Lread_error\n"
         " movq %rdx, %rax\n retq\n"
         ".Leof:\n testq %rcx, %rcx\n jne .Lread_error\n movq $-1, %rax\n retq\n"
         ".Lread_error:\n movq $-2, %rax\n retq\n");

    // Output and diagnostics share a primitive, always with separate handles.
    // For a one-byte write the only valid short count is zero.
    emit("write_byte:\n movq 8(%rbx), %rcx\n jmp .Lwrite\n"
         ".Ldiagnose:\n movq 16(%rbx), %rcx\n"
         ".Lwrite:\n testq %rcx, %rcx\n je .Lwrite_error\n"
         " cmpq $255, %rdi\n ja .Lwrite_error\n"
         " movq $2, %rax\n movq %rdi, %rdx\n movq $1, %r8\n int $129\n movq %r8, %rcx\n"
         " cmpq $2, %rax\n je .Lfull\n testq %rax, %rax\n jne .Lwrite_error\n"
         " cmpq $1, %rcx\n jne .Lwrite_error\n retq\n"
         ".Lfull:\n testq %rcx, %rcx\n jne .Lwrite_error\n retq\n"
         ".Lwrite_error:\n movq $1, %rax\n retq\n");
}

uint64_t program_main(const struct launch *record, size_t length) {
    struct streams s;
    if (!discover(record, length, &s) || !s.input || !s.output || !s.diagnostics) return 2;
#if !__STDC_HOSTED__
    top = (uintptr_t)record + 8192 + STACK;
#endif
    log_handle = s.diagnostics;
    while (!error) {
        struct transfer t = raw(RAW_READ, s.input, 0, 8);
        if (t.status == END && !t.count) break;
        if (t.status != OK || !t.count || t.count > 8) { fail("read failed"); break; }
        for (unsigned i = 0; i < t.count && !error; ++i) {
            char c = t.bytes >> (8*i);
            if (!c) fail("zero byte in source");
            else emit_byte(c);
        }
    }
    end = used;
    if (!error) check_lines();
    emit(".text\n");
    while (peek()) declaration();
    if (stream_entry) runtime();
    else if (imports || !ordinary_entry) fail("missing entry or stream_main required");
    if (!error && !write_bytes(s.output, arena + end, used - end)) fail("output full");
    if (error) {
        log_text("error at line "); number(line, true); log_text(", byte ");
        number(pos, true); log_text(" - "); log_text(error); log_text("\r\n");
    }
    log_text("arena="); number(used, true); log_text(" stack_sample=");
    number(sampled, true); log_text("\r\n");
    return log_lost ? 2 : error ? 1 : 0;
}
