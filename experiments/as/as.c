// Stage 0 AT&T subset to relocatable AMD64 COFF. See README.md for the grammar.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
#include "streams.h"

#ifndef AS_SOURCE_SPACE
#define AS_SOURCE_SPACE (448 * 1024)
#endif
#ifndef AS_OBJECT_SPACE
#define AS_OBJECT_SPACE (128 * 1024)
#endif
#ifndef AS_BSS_LIMIT
#define AS_BSS_LIMIT (768 * 1024)
#endif
#ifndef AS_SYMBOLS
#define AS_SYMBOLS 2048
#endif
#ifndef AS_FIXUPS
#define AS_FIXUPS 4096
#endif

enum { SOURCE_SPACE = AS_SOURCE_SPACE, OBJECT_SPACE = AS_OBJECT_SPACE,
       BSS_LIMIT = AS_BSS_LIMIT, STACK_LIMIT = 256 * 1024,
       SYMBOLS = AS_SYMBOLS, FIXUPS = AS_FIXUPS };
enum section_id { NONE, TEXT, RDATA, DATA, BSS, STACK, ABI };
struct section {
    char name[9]; // Eight COFF bytes plus a local terminator.
    unsigned flags, size, index, raw, cursor, relocations;
};
static struct section sections[] = {
    [TEXT]  = {.name = ".text",  0x60300020},
    [RDATA] = {.name = ".rdata", 0x40400040},
    [DATA]  = {.name = ".data",  0xc0400040},
    [BSS]   = {.name = ".bss",   0xc0400080},
    [STACK] = {.name = ".mdstack", 0x00100800},
    [ABI]   = {.name = ".mdabi", 0x00100800, 16},
};
struct token { unsigned at, len; };
struct symbol {
    struct token name;
    unsigned section, value, index;
    bool global, external, addressed;
};
struct fixup { unsigned section, offset, symbol, at; bool address; };
static struct symbol symbols[SYMBOLS];
static struct fixup fixups[FIXUPS];
static unsigned symbol_count, fixup_count;
static char source[SOURCE_SPACE + 1];  // The extra NUL is the only end-of-input sentinel.
static uint8_t object[OBJECT_SPACE];
// Spec 04 A2, schema 1. ABI 0, AMD64, LP64, System V, program only.
// No flags or additional CPU, runtime or loader requirements.
static const uint8_t program_abi[] = {
    77,101,103,97,45,68,79,83, 1,0,32,0, 0,0,100,134,
    1,1,1,0, 0,0,0,0, 0,0,0,0, 0,0,0,0
};
static unsigned length, pos, current;
static bool writing;
static const char *error;
static unsigned error_at;

static void fail(unsigned at, const char *message) {
    if (!error) {
        error_at = at;
        error = message;
    }
}

static bool digit(char c) { return c >= '0' && c <= '9'; }
static bool letter(char c) {
    return c == '_' || c == '.' || (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z');
}
static char peek(void) {
    while (source[pos] == ' ' || source[pos] == '\t' || source[pos] == '\r') ++pos;
    return source[pos];
}
static bool take(char c) {
    if (peek() != c) return false;
    ++pos;
    return true;
}
static struct token word(void) {
    peek();
    unsigned at = pos;
    if (!letter(source[at])) fail(at, "expected name");
    while (letter(source[pos]) || digit(source[pos])) ++pos;
    if (pos - at > 127) fail(at, "name too long");
    return (struct token){at, pos - at};
}
static bool is(struct token t, const char *name) {
    unsigned i = 0;
    while (i < t.len && name[i] && source[t.at+i] == name[i]) ++i;
    return i == t.len && !name[i];
}

static unsigned intern(struct token name) {
    if (error) return 0;
    for (unsigned i = 0; i < symbol_count; ++i) {
        struct token other = symbols[i].name;
        if (name.len != other.len) continue;
        unsigned j = 0;
        while (j < name.len && source[name.at+j] == source[other.at+j]) ++j;
        if (j == name.len) return i;
    }
    if (symbol_count == SYMBOLS) { fail(name.at, "symbol limit"); return 0; }
    symbols[symbol_count].name = name;
    return symbol_count++;
}

// Return the two's-complement bit pattern. Check before multiplying, including
// the asymmetric signed minimum. .quad also accepts unsigned positive values.
static uint64_t number(uint64_t positive, uint64_t negative) {
    peek();
    unsigned at = pos;
    bool minus = take('-');
    if (!minus) take('+');
    uint64_t n = 0, limit = minus ? negative : positive;
    if (!digit(peek())) fail(at, "expected decimal integer");
    while (!error && digit(source[pos])) {
        unsigned d = source[pos++] - '0';
        if (n > limit / 10 || (n == limit / 10 && d > limit % 10))
            fail(at, "integer out of range");
        else n = n * 10 + d;
    }
    return minus ? 0 - n : n;
}
static unsigned signed32(void) {
    return (unsigned)number(INT32_MAX, 1u << 31);
}
static bool fits_byte(unsigned n) { return n + 128u < 256u; }

static void store(unsigned at, uint64_t value, unsigned width) {
    for (unsigned i = 0; i < width; ++i) object[at+i] = (uint8_t)(value >> (8*i));
}
// A .bss reservation advances the virtual cursor without using object bytes.
static unsigned section_limit(void) { return current == BSS ? BSS_LIMIT : OBJECT_SPACE; }
static void emit(uint64_t value, unsigned width) {
    struct section *s = &sections[current];
    if (error) return;
    unsigned limit = writing ? s->size : section_limit();
    if (width > limit - s->cursor) {
        fail(pos, "section limit");
        return;
    }
    if (writing && current != BSS && value) store(s->raw + s->cursor, value, width);
    s->cursor += width;
}

// Calls and branches use near displacements. Every pointer in initialized data
// needs a linker symbol, even if its target has local linkage.
static void reference(struct token name, bool address) {
    if (error) return;
    if (!writing) {
        if (fixup_count == FIXUPS) { fail(name.at, "fixup limit"); return; }
        unsigned id = intern(name);
        fixups[fixup_count++] = (struct fixup){current, sections[current].cursor, id, name.at, address};
        if (address) symbols[id].addressed = true;
    }
    if (current == TEXT) emit(0, 4);
    else {
        uint64_t addend = 0;
        if (peek() == '+' || peek() == '-') addend = number(INT64_MAX, UINT64_C(1) << 63);
        emit(addend, 8);
    }
}

enum kind { REG, SLOT, IMM, BYTE, R8, FIELD, HANDLE, INDIRECT };
struct operand { enum kind kind; unsigned reg, value; };
static unsigned reg64(struct token t) {
    static const char names[][4] = {"rax", "rcx", "rdx", "rbx", "rsp", "rbp", "rsi", "rdi"};
    for (unsigned i = 0; i < 8; ++i) if (is(t, names[i])) return i;
    fail(t.at, "expected 64-bit register");
    return 0;
}
static struct operand operand(void) {
    if (take('$')) return (struct operand){IMM, 0, signed32()};
    if (take('%')) {
        struct token t = word();
        static const char bytes[][4] = {"al", "cl", "dl", "bl", "spl", "bpl", "sil", "dil"};
        for (unsigned i = 0; i < 8; ++i)
            if (is(t, bytes[i])) return (struct operand){BYTE, i, 0};
        if (is(t, "r8")) return (struct operand){R8, 0, 0};
        return (struct operand){REG, reg64(t), 0};
    }
    unsigned displacement = peek() == '(' ? 0 : signed32();
    if (!take('(') || !take('%')) fail(pos, "expected memory operand");
    unsigned base = reg64(word());
    if (!take(')')) fail(pos, "expected ')'");
    // Keep stream loads distinct from the writable frame and stack slots.
    if (base == 7) return (struct operand){FIELD, base, displacement};
    if (base == 3) return (struct operand){HANDLE, base, displacement};
    if (!displacement && (base <= 2 || base == 6)) return (struct operand){INDIRECT, base, 0};
    if (base != 4 && base != 5) fail(pos, "expected %rsp or %rbp for stack, %rdi or %rbx for streams");
    return (struct operand){SLOT, base, displacement};
}

static void modrm(unsigned field, struct operand rm) {
    unsigned mode = 3;
    if (rm.kind == INDIRECT || rm.kind == SLOT || rm.kind == FIELD || rm.kind == HANDLE) {
        // %rbp needs a displacement even for zero. %rsp needs the SIB byte.
        mode = !rm.value && rm.reg != 5 ? 0 : fits_byte(rm.value) ? 1 : 2;
    }
    emit((mode << 6) | (field << 3) | rm.reg, 1);
    if (mode != 3 && rm.reg == 4) emit(0x24, 1);
    if (mode == 1 || mode == 2) emit(rm.value, mode == 1 ? 1 : 4);
}

// A 32-bit register write zeroes the upper half. Keep these operands
// separate so movq and the launch-record loads retain their old grammar.
static unsigned reg32(void) {
    static const char names[][4] = {"eax", "ecx", "edx", "ebx", "esp", "ebp", "esi", "edi"};
    if (!take('%')) fail(pos, "expected 32-bit register");
    struct token t = word();
    for (unsigned i = 0; i < 8; ++i) if (is(t, names[i])) return i;
    fail(t.at, "expected 32-bit register");
    return 0;
}

static void instruction(struct token op) {
    if (current != TEXT) { fail(op.at, "instruction outside .text"); return; }
    if (is(op, "retq") || is(op, "ret")) { emit(0xc3, 1); return; }
    if (is(op, "leave")) { emit(0xc9, 1); return; }
    if (is(op, "int")) {
        if (!take('$') || number(255, 0) != 129) fail(op.at, "expected $129");
        else emit(0x81cd, 2);
        return;
    }
    unsigned branch = is(op, "je") ? 0x840f : is(op, "jne") ? 0x850f :
                      is(op, "jb") ? 0x820f : is(op, "ja") ? 0x870f :
                      is(op, "jae") ? 0x830f : is(op, "jbe") ? 0x860f :
                      is(op, "jl") ? 0x8c0f : is(op, "jge") ? 0x8d0f :
                      is(op, "jle") ? 0x8e0f : is(op, "jg") ? 0x8f0f : 0;
    if (branch || is(op, "call") || is(op, "callq") || is(op, "jmp")) {
        if (branch) emit(branch, 2);
        else emit(is(op, "jmp") ? 0xe9 : 0xe8, 1);
        reference(word(), false);
        return;
    }
    if (is(op, "leaq")) {
        // RIP points just past the four-byte displacement. LD already
        // computes this REL32 distance once it has placed the data sections.
        struct token name = word();
        if (!take('(') || !take('%') || !is(word(), "rip") || !take(')') ||
            !take(',') || !take('%')) { fail(pos, "expected name(%rip), register"); return; }
        unsigned dst = reg64(word());
        emit(0x8d48, 2);
        emit(5 | (dst << 3), 1);
        reference(name, true);
        return;
    }
    if (is(op, "shlq") || is(op, "shrq")) {
        bool right = is(op, "shrq");
        if (take('$')) {
            unsigned count = number(63, 0);
            if (!take(',') || !take('%')) { fail(pos, "expected register"); return; }
            unsigned dst = reg64(word());
            emit(0xc148, 2);
            emit((right ? 0xe8 : 0xe0) | dst, 1);
            emit(count, 1);
        } else {
            if (!take('%') || !is(word(), "cl") || !take(',') || !take('%')) {
                fail(pos, "expected %cl, register"); return;
            }
            unsigned dst = reg64(word());
            emit(0xd348, 2);
            emit((right ? 0xe8 : 0xe0) | dst, 1);
        }
        return;
    }
    if (is(op, "movzbq")) {
        struct operand src = operand();
        if (!take(',') || !take('%')) { fail(pos, "expected byte source, register"); return; }
        unsigned dst = reg64(word());
        if (src.kind != BYTE && src.kind != INDIRECT && src.kind != SLOT && src.kind != FIELD &&
            !(src.kind == HANDLE && !src.value)) {
            fail(op.at, "invalid byte load"); return;
        }
        emit(0xb60f48, 3);
        modrm(dst, src);
        return;
    }
    if (is(op, "movslq")) {
        unsigned src = reg32();
        if (!take(',') || !take('%')) { fail(pos, "expected register"); return; }
        unsigned dst = reg64(word());
        emit(0x6348, 2);
        modrm(dst, (struct operand){REG, src, 0});
        return;
    }
    // DIV r/m32 uses EDX:EAX as a single unsigned dividend. The
    // compiler clears EDX and supplies the nonzero divisor in ECX.
    if (is(op, "divl")) {
        if (reg32() != 1) fail(op.at, "expected %ecx");
        emit(0xf1f7, 2);
        return;
    }
    if (is(op, "movb")) {
        struct operand src = operand();
        if (!take(',')) fail(pos, "expected ','");
        struct operand dst = operand();
        if (src.kind != BYTE || (dst.kind != INDIRECT && (dst.kind != SLOT || dst.reg != 5)))
            fail(op.at, "invalid byte store");
        else {
            if (src.reg >= 4) emit(0x40, 1);
            emit(0x88, 1);
            modrm(src.reg, dst);
        }
        return;
    }
    if (is(op, "movl") && peek() == '%') {
        unsigned src = reg32();
        if (!take(',')) fail(pos, "expected ','");
        struct operand dst = peek() == '%' ? (struct operand){REG, reg32(), 0} : operand();
        if (dst.kind != REG && dst.kind != INDIRECT && (dst.kind != SLOT || dst.reg != 5)) fail(op.at, "invalid operands");
        emit(0x89, 1);
        modrm(src, dst);
        return;
    }
    if (is(op, "notq") || is(op, "andq") || is(op, "orq")) {
        struct operand a = operand();
        if (a.kind != REG) { fail(op.at, "expected register"); return; }
        if (is(op, "notq")) { emit(0xf748, 2); modrm(2, a); return; }
        if (!take(',')) { fail(pos, "expected ','"); return; }
        struct operand b = operand();
        if (b.kind != REG) { fail(op.at, "expected register"); return; }
        emit(is(op, "andq") ? 0x2148 : 0x0948, 2);
        modrm(a.reg, b);
        return;
    }
    bool mov = is(op, "movq"), add = is(op, "addq"), sub = is(op, "subq");
    bool cmp = is(op, "cmpq"), test = is(op, "testq"), mul = is(op, "imulq");
    // SETcc writes one byte. Keep the destination restricted to AL.
    unsigned set = is(op, "setl") ? 0x9c : is(op, "setne") ? 0x95 :
                   is(op, "sete") ? 0x94 : is(op, "setle") ? 0x9e :
                   is(op, "setge") ? 0x9d : is(op, "setg") ? 0x9f :
                   is(op, "setb") ? 0x92 : is(op, "setae") ? 0x93 :
                   is(op, "setbe") ? 0x96 : is(op, "seta") ? 0x97 : 0;
    if (is(op, "pushq") || is(op, "popq") || is(op, "negq") || set) {
        struct operand a = operand();
        if (set && a.kind == BYTE && a.reg == 0) emit(0xc0000f | (set << 8), 3);
        else if (a.kind != REG || set) fail(op.at, "invalid operand");
        else if (is(op, "negq")) { emit(0xf748, 2); modrm(3, a); }
        else emit((is(op, "pushq") ? 0x50 : 0x58) + a.reg, 1);
        return;
    }
    bool field = is(op, "movl");
    if (!(mov || field || add || sub || cmp || test || mul)) {
        fail(op.at, "unknown instruction");
        return;
    }
    struct operand src = operand();
    if (!take(',')) { fail(pos, "expected ','"); return; }
    if (field) {
        if (src.kind == INDIRECT || src.kind == SLOT || src.kind == FIELD) {
            if (!take('%')) { fail(op.at, "invalid operands"); return; }
            struct token name = word();
            static const char names[][4] = {"eax", "ecx", "edx", "ebx", "esp", "ebp", "esi", "edi"};
            unsigned dst = 8;
            for (unsigned i = 0; i < 8; ++i) if (is(name, names[i])) dst = i;
            if (dst == 8) { fail(op.at, "invalid operands"); return; }
            emit(0x8b, 1);
            modrm(dst, src);
            return;
        }
        fail(op.at, "invalid operands");
        return;
    }
    struct operand dst = operand();
    if (error) return;
    // R8 carries the requested and returned byte counts. Its high register
    // bit lives in REX.B for the immediate move and REX.R for the readback.
    if (mov && src.kind == IMM && dst.kind == R8) {
        emit(0xc0c749, 3); emit(src.value, 4);
        return;
    }
    if (mov && src.kind == R8 && dst.kind == REG) {
        emit(0x894c, 2); modrm(0, dst);
        return;
    }
    emit(0x48, 1);
    if (mul && src.kind == REG && dst.kind == REG) {
        emit(0xaf0f, 2);
        modrm(dst.reg, src);
    } else if ((mov || add || sub || cmp) && src.kind == IMM && dst.kind == REG) {
        bool small = !mov && fits_byte(src.value);
        emit(mov ? 0xc7 : small ? 0x83 : 0x81, 1);
        modrm(sub ? 5 : cmp ? 7 : 0, dst);
        emit(src.value, small ? 1 : 4);
    } else if (mov && (src.kind == SLOT || src.kind == HANDLE || src.kind == INDIRECT) && dst.kind == REG) {
        emit(0x8b, 1);
        modrm(dst.reg, src);
    } else if (src.kind == REG && ((dst.kind == REG && !mul)
                                  || (mov && (dst.kind == SLOT || dst.kind == INDIRECT)))) {
        emit(mov ? 0x89 : add ? 0x01 : sub ? 0x29 : cmp ? 0x39 : 0x85, 1);
        modrm(src.reg, dst);
    } else fail(op.at, "invalid operands");
}

static void statement(bool first) {
    struct token op = word();
    if (take(':')) {
        if (!current) fail(op.at, "label outside section");
        if (!writing) {
            struct symbol *s = &symbols[intern(op)];
            if (s->section || s->external) fail(op.at, "duplicate or external definition");
            s->section = current;
            s->value = sections[current].cursor;
        }
        return;
    }
    if (is(op, ".role")) {
        if (!first) fail(op.at, "role must come first");
        else if (!is(word(), "program")) fail(op.at, "expected program role");
        else if (!writing) sections[ABI].size = 32;
        return;
    }
    if (is(op, ".globl") || is(op, ".extern")) {
        struct token name = word();
        if (writing) return;
        struct symbol *s = &symbols[intern(name)];
        if (s->global || s->external || (s->section && is(op, ".extern")))
            fail(name.at, "conflicting declaration");
        if (is(op, ".extern")) s->external = true;
        else s->global = true;
        return;
    }
    bool directive = is(op, ".section");
    if (directive) op = word();
    for (unsigned i = TEXT; i <= BSS; ++i) {
        if (is(op, sections[i].name)) { current = i; return; }
    }
    if (directive) fail(op.at, "unknown section");
    else if (is(op, ".stack")) {
        // The declaration applies to the whole object. Leave the current
        // payload section alone, even when it is reopened around .stack.
        unsigned n = (unsigned)number(STACK_LIMIT, 0);
        if (!n || n % 4096) fail(op.at, "stack size");
        else if (writing) store(sections[STACK].raw, n, 8);
        else if (sections[STACK].size) fail(op.at, "duplicate stack");
        else sections[STACK].size = 8;
    } else if (is(op, ".zero") && current >= RDATA && current <= BSS) {
        unsigned n = (unsigned)number(section_limit(), 0);
        emit(0, n);
    } else if (is(op, ".byte") && (current == RDATA || current == DATA)) {
        emit(number(255, 0), 1);
    } else if (is(op, ".quad") && (current == RDATA || current == DATA)) {
        if (letter(peek())) reference(word(), true);
        else emit(number(UINT64_MAX, UINT64_C(1) << 63), 8);
    } else if (source[op.at] == '.') fail(op.at, "unknown or misplaced directive");
    else instruction(op);
}

// Reparse immutable input to write payloads at their final offsets. This allows
// sections to be reopened without separate large staging buffers per section.
static void parse(void) {
    bool first = true;
    current = NONE;
    pos = 0;
    while (!error && pos < length) {
        if (peek() && peek() != '\n' && peek() != '#') {
            statement(first);
            first = false;
        }
        if (take('#')) while (pos < length && source[pos] != '\n') ++pos;
        if (pos < length && !take('\n')) fail(pos, "unexpected trailing input");
    }
}

static bool needs_coff_symbol(const struct symbol *s) {
    return s->global || s->external || s->addressed;
}

// Size and emit the same set of relocations. A branch to a local
// text label is the only fixup the assembler resolves on its own.
static bool needs_relocation(unsigned section, const struct symbol *target) {
    return section != TEXT || target->section != TEXT || target->global;
}

static unsigned layout(void) {
    unsigned count = 0, nsyms = 0, strings = 4;
    for (unsigned i = TEXT; i <= BSS; ++i) {
        struct section *s = &sections[i];
        s->size = s->cursor;
        s->cursor = 0;
        if (s->size) s->index = ++count;
    }
    if (!count) fail(pos, "empty object");
    if (sections[ABI].size == 32 && !sections[TEXT].size) fail(pos, "program requires .text");
    if (sections[STACK].size) sections[STACK].index = ++count;
    sections[ABI].index = ++count;
    for (unsigned i = 0; i < symbol_count; ++i) {
        struct symbol *s = &symbols[i];
        if (!s->external && !s->section) fail(s->name.at, "undefined symbol");
        if (s->section && s->value >= sections[s->section].size)
            fail(s->name.at, "label outside section contents");
        if (needs_coff_symbol(s)) {
            s->index = nsyms++;
            if (s->name.len > 8) strings += s->name.len + 1;
        }
    }
    unsigned nrel = 0;
    for (unsigned i = 0; i < fixup_count; ++i) {
        struct fixup *p = &fixups[i];
        struct symbol *s = &symbols[p->symbol];
        if (p->section == TEXT && p->address && (s->section < RDATA || s->section > BSS))
            fail(p->at, "expected data address");
        if (!p->address && !s->external && s->section != TEXT)
            fail(p->at, "branch target outside .text");
        if (needs_relocation(p->section, s)) {
            ++sections[p->section].relocations;
            ++nrel;
        }
    }

    // At most three OBJECT_SPACE-sized payloads, two records and bounded tables.
    // Check the complete file before writing any bytes on the second pass.
    unsigned end = 20 + 40 * count;
    for (unsigned i = TEXT; i <= ABI; ++i) {
        if (!sections[i].size || i == BSS) continue;
        sections[i].raw = end;
        end += sections[i].size;
    }
    unsigned table = end + 10 * nrel;
    unsigned pool = table + 18 * nsyms;
    if (pool + strings > OBJECT_SPACE) fail(pos, "object limit");
    if (error) return 0;
    writing = true;
    parse();
    if (error) return 0;

    store(0, 0x8664, 2);
    store(2, count, 2);
    store(8, table, 4);
    store(12, nsyms, 4);
    for (unsigned i = TEXT; i <= ABI; ++i) {
        struct section *s = &sections[i];
        if (!s->size) continue;
        unsigned row = 20 + 40 * (s->index - 1);
        for (unsigned j = 0; j < 8; ++j) object[row+j] = s->name[j];
        store(row+16, s->size, 4);
        store(row+20, s->raw, 4);
        store(row+36, s->flags, 4);
        if (s->relocations) {
            store(row+24, end, 4);
            store(row+32, s->relocations, 2);
        }
        for (unsigned k = 0; k < fixup_count; ++k) {
            struct fixup *p = &fixups[k];
            if (p->section != i) continue;
            struct symbol *target = &symbols[p->symbol];
            if (!needs_relocation(i, target)) {
                store(s->raw + p->offset, target->value - (p->offset + 4), 4);
            } else {
                store(end, p->offset, 4);
                store(end+4, target->index, 4);
                store(end+8, i == TEXT ? 4 : 1, 2);
                end += 10;
            }
        }
    }
    if (sections[ABI].size == 32) {
        for (unsigned i = 0; i < 32; ++i) object[sections[ABI].raw+i] = program_abi[i];
    } else {
        for (unsigned i = 0; i < 16; ++i) object[sections[ABI].raw+i] = "MD0-SYSV-LP64-NR"[i];
    }
    store(pool, strings, 4);
    unsigned next = 4;
    for (unsigned i = 0; i < symbol_count; ++i) {
        struct symbol *s = &symbols[i];
        if (!needs_coff_symbol(s)) continue;
        unsigned row = table + 18 * s->index, dest = row;
        if (s->name.len > 8) {
            store(row+4, next, 4);
            dest = pool + next;
            next += s->name.len + 1;
        }
        for (unsigned j = 0; j < s->name.len; ++j) object[dest+j] = source[s->name.at+j];
        store(row+8, s->value, 4);
        store(row+12, sections[s->section].index, 2);
        object[row+16] = s->global || s->external ? 2 : 3;
    }
    return pool + strings;
}

static bool send(uint32_t handle, const uint8_t *data, unsigned n) {
    while (n) {
        unsigned k = n > 8 ? 8 : n;
        uint64_t bytes = 0;
        for (unsigned i = 0; i < k; ++i) bytes |= (uint64_t)data[i] << (8*i);
        struct transfer t = raw(RAW_WRITE, handle, bytes, k);
        if (t.status != OK || t.count != k) return false;
        data += k;
        n -= k;
    }
    return true;
}
static bool message(uint32_t handle, const char *s) {
    unsigned n = 0;
    while (s[n]) ++n;
    return send(handle, (const uint8_t *)s, n);
}
static bool decimal(uint32_t handle, unsigned n) {
    uint8_t buf[10];
    unsigned i = sizeof buf;
    do { buf[--i] = '0' + n % 10; n /= 10; } while (n);
    return send(handle, buf+i, sizeof buf - i);
}

uint64_t program_main(const struct launch *record, size_t size) {
    struct streams s;
    if (!discover(record, size, &s) || !s.input || !s.output || !s.diagnostics) return 2;
    while (!error) {
        struct transfer t = raw(RAW_READ, s.input, 0, 8);
        if (t.status == END && !t.count) break;
        if (t.status != OK || !t.count || t.count > 8) { fail(length, "read failed"); break; }
        for (unsigned i = 0; i < t.count; ++i) {
            char c = t.bytes >> (8*i);
            if (!c) { fail(length, "zero byte in source"); break; }
            if (length == SOURCE_SPACE) { fail(length, "input limit"); break; }
            source[length++] = c;
        }
    }
    parse();
    if (!error) {
        unsigned bytes = layout();
        if (!error && !send(s.output, object, bytes)) fail(length, "output full");
    }
    uint32_t log = s.diagnostics;
    if (!error) return message(log, "assembled\r\n") ? 0 : 2;
    unsigned line = 1, column = 1;
    for (unsigned i = 0; i < error_at; ++i) {
        if (source[i] == '\n') { ++line; column = 1; }
        else ++column;
    }
    return message(log, "line ") && decimal(log, line) && message(log, ", column ")
        && decimal(log, column) && message(log, ": ") && message(log, error)
        && message(log, "\r\n") ? 1 : 2;
}
