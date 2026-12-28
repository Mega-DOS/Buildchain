// Throwaway guest compiler for the Core #65 feasibility experiment.
// Mega-DOS contributors and OpenAI Codex. MIT, see Core LICENSE.
#include "streams.h"

enum { SPACE = 128 * 1024, STACK = 256 * 1024 };
struct name { unsigned at, len; };
static char arena[SPACE]; // source followed by staged assembly, monotonically allocated
static unsigned end, pos, used, nlocal, nfunc, labels, depth;
static unsigned line = 1;
static struct name locals[32], funcs[32];
static bool unary[32];
static const char *error;
static uintptr_t top, sampled;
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
    if (log_handle) write_bytes(log_handle, s, n);
}
static void emit_byte(char c) {
    if (error) return;
    if (used == SPACE) fail("arena exhausted");
    else arena[used++] = c;
}
static void emit(const char *s) { while (*s) emit_byte(*s++); }
static void number(unsigned x, bool log) {
    char buf[11];
    unsigned i = sizeof buf;
    do { buf[--i] = '0' + x % 10; x /= 10; } while (x);
    if (log) write_bytes(log_handle, buf + i, sizeof buf - i);
    else while (i < sizeof buf) emit_byte(buf[i++]);
}
static bool enter(void) {
    uintptr_t sp;
    __asm__ volatile("movq %%rsp, %0" : "=r"(sp));
    if (top - sp > sampled) sampled = top - sp;
    if (++depth > 64) fail("nesting limit");
    return !error;
}
static bool digit(char c) { return c >= '0' && c <= '9'; }
static bool letter(char c) {
    return c == '_' || (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z');
}
static char peek(void) {
    while (!error && pos < end) {
        char c = arena[pos];
        if (c == '\n') ++line;
        else if (c != ' ' && c != '\r' && c != '\t') return c;
        ++pos;
    }
    return 0;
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
static struct name ident(void) {
    if (!letter(peek())) fail("expected identifier");
    unsigned start = pos;
    while (pos < end && (letter(arena[pos]) || digit(arena[pos]))) ++pos;
    return (struct name){start, pos - start};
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
static void define(struct name id) {
    if (nlocal == 32 || lookup(id, locals, nlocal) >= 0 || lookup(id, funcs, nfunc) >= 0)
        fail("duplicate name, shadowing, or local limit");
    else locals[nlocal++] = id;
}
static void expr(unsigned min);
static void primary(void) {
    if (take('(')) { expr(1); need(')'); }
    else if (take('-')) { expr(4); emit(" negq %rax\n"); }
    else if (digit(peek())) {
        unsigned value = 0, start = pos;
        while (pos < end && digit(arena[pos])) {
            if (value > 99999999 || (pos != start && arena[start] == '0')) {
                fail("expected small decimal constant"); return;
            }
            value = value * 10 + arena[pos++] - '0';
        }
        emit(" movq $"); number(value, false); emit(", %rax\n");
    } else if (letter(peek())) {
        struct name id = ident();
        if (take('(')) {
            int i = lookup(id, funcs, nfunc);
            if (i < 0) { fail("unknown function"); return; }
            if (unary[i]) { expr(1); emit(" movq %rax, %rdi\n"); }
            need(')'); emit(" call "); symbol(id); emit("\n");
        } else {
            emit(" movq "); slot(lookup(id, locals, nlocal)); emit(", %rax\n");
        }
    } else fail("expected expression");
}
static void expr(unsigned min) {
    if (!enter()) return;
    primary();
    while (!error) {
        char c = peek();
        unsigned priority = c == '<' ? 1 : (c == '+' || c == '-') ? 2 : c == '*' ? 3 : 0;
        if (priority < min) break;
        ++pos;
        // Preserve call alignment while the right operand is being evaluated.
        emit(" subq $16, %rsp\n movq %rax, (%rsp)\n");
        expr(priority + 1);
        emit(" movq %rax, %rcx\n movq (%rsp), %rax\n addq $16, %rsp\n");
        if (c == '<') emit(" cmpq %rcx, %rax\n setl %al\n movzbq %al, %rax\n");
        else emit(c == '+' ? " addq %rcx, %rax\n" : c == '-' ? " subq %rcx, %rax\n" :
                  " imulq %rcx, %rax\n");
    }
    --depth;
}
static void label(unsigned n) { emit(".L"); number(n, false); }
static void statements(void) {
    if (!enter()) return;
    bool returned = false;
    while (!error && peek() != '}') {
        if (keyword("return")) {
            returned = true;
            expr(1); need(';'); emit(" leave\n retq\n");
            if (peek() != '}' || depth != 1) fail("expected one final return per function");
            break;
        }
        if (keyword("while")) {
            unsigned n = labels; labels += 2;
            label(n); emit(":\n"); need('('); expr(1); need(')');
            emit(" testq %rax, %rax\n je "); label(n+1); emit("\n");
            need('{'); statements(); need('}');
            emit(" jmp "); label(n); emit("\n"); label(n+1); emit(":\n");
        } else {
            bool decl = keyword("long");
            if (decl && depth != 1) fail("declarations require function scope");
            struct name id = ident();
            need('='); expr(1); need(';');
            if (decl) define(id);
            emit(" movq %rax, "); slot(lookup(id, locals, nlocal)); emit("\n");
        }
    }
    if (depth == 1 && !returned) fail("expected final return");
    --depth;
}
static void function(void) {
    if (!keyword("long")) { fail("expected long function"); return; }
    struct name name = ident();
    if (nfunc == 32 || lookup(name, funcs, nfunc) >= 0) {
        fail("duplicate function or function limit"); return;
    }
    need('(');
    bool arg = keyword("long");
    if (!arg && !keyword("void")) fail("expected long or void parameter list");
    funcs[nfunc] = name; unary[nfunc++] = arg; nlocal = 0;
    emit(".globl "); symbol(name); emit("\n"); symbol(name);
    emit(":\n pushq %rbp\n movq %rsp, %rbp\n subq $256, %rsp\n");
    if (arg) { define(ident()); emit(" movq %rdi, -8(%rbp)\n"); }
    need(')'); need('{'); statements(); need('}');
}
uint64_t program_main(const struct launch *record, size_t length) {
    struct streams s;
    if (!discover(record, length, &s) || !s.input || !s.output || !s.diagnostics) return 2;
    top = (uintptr_t)record + 8192 + STACK;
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
    emit(".text\n");
    while (peek()) function();
    if (!nfunc) fail("expected a function");
    if (!error && !write_bytes(s.output, arena + end, used - end)) fail("output full");
    if (error) {
        log_text("error at line "); number(line, true); log_text(", byte ");
        number(pos, true); log_text(" - "); log_text(error); log_text("\r\n");
    }
    log_text("arena="); number(used, true); log_text(" stack_sample=");
    number(sampled, true); log_text("\r\n");
    return error ? 1 : 0;
}
