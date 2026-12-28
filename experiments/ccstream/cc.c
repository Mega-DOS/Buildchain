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
static bool unary[32];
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
static char peek(void) {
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
        if ((c == '+' || c == '-') && pos + 1 < end && arena[pos+1] == c) {
            fail("increment or decrement unsupported"); return 0;
        }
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
static void statements(void) {
    if (!enter()) return;
    bool returned = false;
    while (!error && peek() != '}') {
        if (keyword("return")) {
            returned = true;
            expr(1); need(';'); emit(" leave\n retq\n");
            if (peek() != '}') fail("expected end of block after return");
            break;
        }
        bool loop = keyword("while");
        if (loop || keyword("if")) {
            unsigned n = labels; labels += 2;
            if (loop) { label(n); emit(":\n"); }
            need('('); expr(1); need(')');
            emit(" testq %rax, %rax\n je "); label(n+1); emit("\n");
            need('{'); statements(); need('}');
            if (loop) { emit(" jmp "); label(n); emit("\n"); }
            label(n+1); emit(":\n");
        } else if (keyword("diagnose")) {
            diagnostic();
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
    if (keyword("void")) {
        if (!keyword("diagnose") || diagnostic_declared) fail("expected diagnose declaration");
        need('(');
        if (!keyword("const") || !keyword("char")) fail("expected const char");
        need('*'); ident(); need(')'); need(';');
        imports = diagnostic_declared = true;
        return;
    }
    if (!keyword("long")) { fail("expected long function"); return; }
    struct name name = ident();
    if (nfunc == 32 || lookup(name, funcs, nfunc) >= 0) {
        fail("duplicate function or function limit"); return;
    }
    need('(');
    bool arg = keyword("long");
    if (!arg && !keyword("void")) fail("expected long or void parameter list");
    funcs[nfunc] = name; unary[nfunc++] = arg; nlocal = 0;
    if (arg) define(ident());
    need(')');
    bool write = named(name, "write_byte");
    if (write || named(name, "read_byte") || named(name, "have_input") || named(name, "have_output")) {
        if (arg != write) fail("wrong stream prototype");
        need(';');
        imports = true;
        return;
    }
    if (named(name, "stream_main") || named(name, "program_main")) {
        if (arg || stream_entry || ordinary_entry) fail("expected one entry with no arguments");
        stream_entry = named(name, "stream_main");
        ordinary_entry = !stream_entry;
    }
    emit(".globl "); symbol(name); emit("\n"); symbol(name);
    emit(":\n pushq %rbp\n movq %rsp, %rbp\n subq $256, %rsp\n");
    if (arg) emit(" movq %rdi, -8(%rbp)\n");
    need('{'); statements(); need('}');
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
    while (peek()) function();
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
