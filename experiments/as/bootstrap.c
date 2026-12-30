// experiments/as/bootstrap.c | Complete Stage 0 replacement-AS source.
// This file is self-contained for the preprocessing-free bootstrap compiler.
// It preserves AS's parser, encoders, layout, fixups and diagnostics.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
typedef unsigned char uint8_t;
typedef unsigned long uint64_t;
typedef int int32_t;
typedef long int64_t;

enum { INT32_MIN = -2147483647 - 1, INT32_MAX = 2147483647,
       SOURCE_SPACE = 448 * 1024, OBJECT_SPACE = 128 * 1024,
       BSS_LIMIT = 768 * 1024, STACK_LIMIT = 256 * 1024,
       SYMBOLS = 2048, FIXUPS = 4096, ITEMS = SYMBOLS + FIXUPS,
       STREAM_OUTPUT = 2, STREAM_LOG = 3 };
enum section_id { NONE, TEXT, RDATA, DATA, BSS, STACK, ABI };
enum kind { REG, SLOT, IMM, BYTE, R8, FIELD, HANDLE, INDIRECT };
struct section {
    char name[9];
    unsigned flags, size, index, raw, cursor, relocations;
};
static struct section sections[] = {
    {.name = "", 0},
    {.name = ".text", 0x60300020},
    {.name = ".rdata", 0x40400040},
    {.name = ".data", 0xc0400040},
    {.name = ".bss", 0xc0400080},
    {.name = ".mdstack", 0x00100800},
    {.name = ".mdabi", 0x00100800}
};
struct item {
    unsigned at, len, value, index;
    unsigned offset, symbol, properties;
};
static struct item items[ITEMS];
static uint8_t source[SOURCE_SPACE + 1];
static uint8_t object[OBJECT_SPACE];
static uint8_t digits[10];
static const uint8_t abi[] = "MD0-SYSV-LP64-NR";
static const uint8_t coff_names[] = {
    46,116,101,120,116,0,0,0,
    46,114,100,97,116,97,0,0,
    46,100,97,116,97,0,0,0,
    46,98,115,115,0,0,0,0,
    46,109,100,115,116,97,99,107,
    46,109,100,97,98,105,0,0
};
static unsigned symbol_count;
static unsigned fixup_count;
// Spec 04 A2, schema 1. ABI 0, AMD64, LP64, System V, program only.
// No flags or additional CPU, runtime or loader requirements.
static const uint8_t program_abi[] = {
    77,101,103,97,45,68,79,83, 1,0,32,0, 0,0,100,134,
    1,1,1,0, 0,0,0,0, 0,0,0,0, 0,0,0,0
};
static unsigned length;
static unsigned pos;
static unsigned current;
static unsigned writing;
static const char *error;
static unsigned error_at;

static unsigned item_section(const struct item *p) { return p->properties & 7; }
static bool item_global(const struct item *p) { return p->properties & 8; }
static bool item_external(const struct item *p) { return p->properties & 16; }
static bool item_addressed(const struct item *p) { return p->properties & 32; }
static bool item_address(const struct item *p) { return p->properties & 64; }
static unsigned item_with_section(unsigned properties, unsigned section) {
    return (properties & 4294967288u) | section;
}
static unsigned item_with_property(unsigned properties, unsigned property) {
    return properties | property;
}

static void fail(unsigned at, const char *message) {
    if (!error) {
        error_at = at;
        error = message;
    }
}

static bool digit(unsigned c) { return c >= '0' && c <= '9'; }
static bool letter(unsigned c) {
    return c == '_' || c == '.' || (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z');
}
static unsigned peek(void) {
    while (source[pos] == ' ' || source[pos] == 9 || source[pos] == 13) { pos += 1; }
    return source[pos];
}
static bool take(unsigned c) {
    if (peek() != c) return false;
    pos += 1;
    return true;
}
static uint64_t token(unsigned at, unsigned len) {
    return ((uint64_t)at << 32) | len;
}
static unsigned token_at(uint64_t t) { return t >> 32; }
static unsigned token_len(uint64_t t) { return t; }
static uint64_t word(void) {
    unsigned first = peek();
    unsigned at = pos;
    if (!letter(first)) fail(at, "expected name");
    while (letter(source[pos]) || digit(source[pos])) { pos += 1; }
    if (pos - at > 127) fail(at, "name too long");
    return token(at, pos-at);
}
static bool is(uint64_t t, const void *name) {
    const uint8_t *p = name;
    unsigned i = 0;
    while (i < token_len(t) && p[i] && source[token_at(t)+i] == p[i]) ++i;
    return i == token_len(t) && !p[i];
}

static unsigned intern(uint64_t name) {
    if (error) return 0;
    for (unsigned i = 0; i < symbol_count; ++i) {
        struct item *other = &items[i];
        if (token_len(name) != other->len) continue;
        unsigned j = 0;
        while (j < token_len(name) &&
               source[token_at(name)+j] == source[other->at+j]) ++j;
        if (j == token_len(name)) return i;
    }
    if (symbol_count == SYMBOLS) {
        fail(token_at(name), "symbol limit");
        return 0;
    }
    unsigned id = symbol_count;
    struct item *fresh = &items[id];
    fresh->at = token_at(name);
    fresh->len = token_len(name);
    symbol_count += 1;
    return id;
}

static uint64_t divide10(uint64_t v, uint64_t *remainder) {
    uint64_t quotient = 0;
    uint64_t rest = 0;
    for (unsigned step = 0; step < 64; ++step) {
        rest = (rest << 1) | ((v >> (63-step)) & 1);
        quotient = quotient << 1;
        if (rest >= 10) {
            rest = rest - 10;
            quotient = quotient + 1;
        }
    }
    *remainder = rest;
    return quotient;
}

// Return the two's-complement bit pattern while checking every decimal digit.
static uint64_t number(uint64_t positive, uint64_t negative) {
    unsigned first = peek();
    unsigned at = pos;
    bool minus = take('-');
    if (!minus && peek() == '+') pos += 1;
    uint64_t n = 0;
    uint64_t limit = minus ? negative : positive;
    if (!digit(first) && first != '-' && first != '+') fail(at, "expected decimal integer");
    if (!digit(peek())) fail(at, "expected decimal integer");
    while (!error && digit(source[pos])) {
        unsigned d = source[pos] - '0';
        pos += 1;
        uint64_t remainder = 0;
        uint64_t quotient = divide10(limit, &remainder);
        if (n > quotient || (n == quotient && d > remainder))
            fail(at, "integer out of range");
        else n = n * 10 + d;
    }
    return minus ? 0 - n : n;
}
static unsigned signed32(void) {
    return number(INT32_MAX, 1u << 31);
}
static bool fits_byte(unsigned n) { return n + 128 < 256; }

static void store(unsigned at, uint64_t value, unsigned width) {
    for (unsigned i = 0; i < width; ++i) object[at+i] = value >> (8*i);
}
static unsigned section_limit(void) { return current == BSS ? BSS_LIMIT : OBJECT_SPACE; }
static void emit(uint64_t value, unsigned width) {
    unsigned id = current;
    struct section *s = &sections[id];
    if (error) return;
    unsigned limit = writing ? s->size : section_limit();
    if (width > limit - s->cursor) {
        fail(pos, "section limit");
        return;
    }
    if (writing && current != BSS && value) store(s->raw + s->cursor, value, width);
    s->cursor = s->cursor + width;
}

static void reference(uint64_t name, bool address) {
    if (error) return;
    if (!writing) {
        if (fixup_count == FIXUPS) {
            fail(token_at(name), "fixup limit");
            return;
        }
        unsigned id = intern(name);
        unsigned row = SYMBOLS + fixup_count;
        struct item *p = &items[row];
        p->properties = item_with_section(p->properties, current);
        unsigned owner = current;
        struct section *s = &sections[owner];
        p->offset = s->cursor;
        p->symbol = id;
        p->at = token_at(name);
        if (address) p->properties = item_with_property(p->properties, 64);
        struct item *target = &items[id];
        if (address) target->properties = item_with_property(target->properties, 32);
        fixup_count += 1;
    }
    if (current == TEXT) emit(0, 4);
    else {
        uint64_t addend = 0;
        if (peek() == '+' || peek() == '-')
            addend = number(((uint64_t)0-1) >> 1, (uint64_t)1 << 63);
        emit(addend, 8);
    }
}

static uint64_t make_operand(unsigned kind, unsigned reg, unsigned value) {
    return ((uint64_t)kind << 40) | ((uint64_t)reg << 32) | value;
}
static unsigned operand_kind(uint64_t value) { return value >> 40; }
static unsigned operand_reg(uint64_t value) { return (value >> 32) & 255; }
static unsigned operand_value(uint64_t value) { return value; }
static unsigned reg64(uint64_t t) {
    if (is(t, "rax")) return 0;
    if (is(t, "rcx")) return 1;
    if (is(t, "rdx")) return 2;
    if (is(t, "rbx")) return 3;
    if (is(t, "rsp")) return 4;
    if (is(t, "rbp")) return 5;
    if (is(t, "rsi")) return 6;
    if (is(t, "rdi")) return 7;
    fail(token_at(t), "expected 64-bit register");
    return 0;
}
static uint64_t operand(void) {
    if (take('$')) return make_operand(IMM, 0, signed32());
    if (take('%')) {
        uint64_t t = word();
        if (is(t, "al")) return make_operand(BYTE, 0, 0);
        if (is(t, "cl")) return make_operand(BYTE, 1, 0);
        if (is(t, "dl")) return make_operand(BYTE, 2, 0);
        if (is(t, "bl")) return make_operand(BYTE, 3, 0);
        if (is(t, "spl")) return make_operand(BYTE, 4, 0);
        if (is(t, "bpl")) return make_operand(BYTE, 5, 0);
        if (is(t, "sil")) return make_operand(BYTE, 6, 0);
        if (is(t, "dil")) return make_operand(BYTE, 7, 0);
        if (is(t, "r8")) return make_operand(R8, 0, 0);
        return make_operand(REG, reg64(t), 0);
    }
    unsigned displacement = peek() == '(' ? 0 : signed32();
    if (!take('(') || !take('%')) fail(pos, "expected memory operand");
    unsigned base = reg64(word());
    if (!take(')')) fail(pos, "expected ')'");
    if (base == 7) return make_operand(FIELD, base, displacement);
    if (base == 3) return make_operand(HANDLE, base, displacement);
    if (!displacement && (base <= 2 || base == 6)) return make_operand(INDIRECT, base, 0);
    if (base != 4 && base != 5)
        fail(pos, "expected %rsp or %rbp for stack, %rdi or %rbx for streams");
    return make_operand(SLOT, base, displacement);
}

static void modrm(unsigned field, uint64_t rm) {
    unsigned kind = operand_kind(rm);
    unsigned reg = operand_reg(rm);
    unsigned value = operand_value(rm);
    unsigned mode = 3;
    if (kind == INDIRECT || kind == SLOT || kind == FIELD || kind == HANDLE)
        mode = !value && reg != 5 ? 0 : fits_byte(value) ? 1 : 2;
    emit((mode << 6) | (field << 3) | reg, 1);
    if (mode != 3 && reg == 4) emit(0x24, 1);
    if (mode == 1 || mode == 2) emit(value, mode == 1 ? 1 : 4);
}

static unsigned reg32_name(uint64_t t) {
    if (is(t, "eax")) return 0;
    if (is(t, "ecx")) return 1;
    if (is(t, "edx")) return 2;
    if (is(t, "ebx")) return 3;
    if (is(t, "esp")) return 4;
    if (is(t, "ebp")) return 5;
    if (is(t, "esi")) return 6;
    if (is(t, "edi")) return 7;
    fail(token_at(t), "expected 32-bit register");
    return 0;
}
static unsigned reg32(void) {
    if (!take('%')) fail(pos, "expected 32-bit register");
    return reg32_name(word());
}

static void instruction(uint64_t op) {
    if (current != TEXT) { fail(token_at(op), "instruction outside .text"); return; }
    if (is(op, "retq") || is(op, "ret")) { emit(0xc3, 1); return; }
    if (is(op, "leave")) { emit(0xc9, 1); return; }
    if (is(op, "int")) {
        if (!take('$') || number(255, 0) != 129) fail(token_at(op), "expected $129");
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
        uint64_t name = word();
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
        uint64_t src = operand();
        if (!take(',') || !take('%')) { fail(pos, "expected byte source, register"); return; }
        unsigned dst = reg64(word());
        unsigned kind = operand_kind(src);
        if (kind != BYTE && kind != INDIRECT && kind != SLOT && kind != FIELD &&
            !(kind == HANDLE && !operand_value(src))) {
            fail(token_at(op), "invalid byte load"); return;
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
        modrm(dst, make_operand(REG, src, 0));
        return;
    }
    // DIV r/m32 uses EDX:EAX as a single unsigned dividend. The
    // compiler clears EDX and supplies the nonzero divisor in ECX.
    if (is(op, "divl")) {
        if (reg32() != 1) fail(token_at(op), "expected %ecx");
        emit(0xf1f7, 2);
        return;
    }
    if (is(op, "movb")) {
        uint64_t src = operand();
        if (!take(',')) fail(pos, "expected ','");
        uint64_t dst = operand();
        if (operand_kind(src) != BYTE || (operand_kind(dst) != INDIRECT && (operand_kind(dst) != SLOT || operand_reg(dst) != 5)))
            fail(token_at(op), "invalid byte store");
        else {
            if (operand_reg(src) >= 4) emit(0x40, 1);
            emit(0x88, 1);
            modrm(operand_reg(src), dst);
        }
        return;
    }
    if (is(op, "movl") && peek() == '%') {
        unsigned src = reg32();
        if (!take(',')) fail(pos, "expected ','");
        uint64_t dst = peek() == '%' ? make_operand(REG, reg32(), 0) : operand();
        if (operand_kind(dst) != REG && operand_kind(dst) != INDIRECT && (operand_kind(dst) != SLOT || operand_reg(dst) != 5)) fail(token_at(op), "invalid operands");
        emit(0x89, 1);
        modrm(src, dst);
        return;
    }
    if (is(op, "notq") || is(op, "andq") || is(op, "orq")) {
        uint64_t a = operand();
        if (operand_kind(a) != REG) { fail(token_at(op), "expected register"); return; }
        if (is(op, "notq")) { emit(0xf748, 2); modrm(2, a); return; }
        if (!take(',')) { fail(pos, "expected ','"); return; }
        uint64_t b = operand();
        if (operand_kind(b) != REG) { fail(token_at(op), "expected register"); return; }
        emit(is(op, "andq") ? 0x2148 : 0x0948, 2);
        modrm(operand_reg(a), b);
        return;
    }
    bool mov = is(op, "movq");
    bool add = is(op, "addq");
    bool sub = is(op, "subq");
    bool cmp = is(op, "cmpq");
    bool test = is(op, "testq");
    bool mul = is(op, "imulq");
    // SETcc writes one byte. Keep the destination restricted to AL.
    unsigned set = is(op, "setl") ? 0x9c : is(op, "setne") ? 0x95 :
                   is(op, "sete") ? 0x94 : is(op, "setle") ? 0x9e :
                   is(op, "setge") ? 0x9d : is(op, "setg") ? 0x9f :
                   is(op, "setb") ? 0x92 : is(op, "setae") ? 0x93 :
                   is(op, "setbe") ? 0x96 : is(op, "seta") ? 0x97 : 0;
    if (is(op, "pushq") || is(op, "popq") || is(op, "negq") || set) {
        uint64_t a = operand();
        if (set && operand_kind(a) == BYTE && operand_reg(a) == 0) emit(0xc0000f | (set << 8), 3);
        else if (operand_kind(a) != REG || set) fail(token_at(op), "invalid operand");
        else if (is(op, "negq")) { emit(0xf748, 2); modrm(3, a); }
        else emit((is(op, "pushq") ? 0x50 : 0x58) + operand_reg(a), 1);
        return;
    }
    bool field = is(op, "movl");
    if (!(mov || field || add || sub || cmp || test || mul)) {
        fail(token_at(op), "unknown instruction");
        return;
    }
    uint64_t src = operand();
    if (!take(',')) { fail(pos, "expected ','"); return; }
    if (field) {
        if (operand_kind(src) == INDIRECT || operand_kind(src) == SLOT || operand_kind(src) == FIELD) {
            if (!take('%')) { fail(token_at(op), "invalid operands"); return; }
            uint64_t name = word();
            unsigned dst = reg32_name(name);
            if (error) return;
            emit(0x8b, 1);
            modrm(dst, src);
            return;
        }
        fail(token_at(op), "invalid operands");
        return;
    }
    uint64_t dst = operand();
    if (error) return;
    // R8 carries the requested and returned byte counts. Its high register
    // bit lives in REX.B for the immediate move and REX.R for the readback.
    if (mov && operand_kind(src) == IMM && operand_kind(dst) == R8) {
        emit(0xc0c749, 3); emit(operand_value(src), 4);
        return;
    }
    if (mov && operand_kind(src) == R8 && operand_kind(dst) == REG) {
        emit(0x894c, 2); modrm(0, dst);
        return;
    }
    emit(0x48, 1);
    if (mul && operand_kind(src) == REG && operand_kind(dst) == REG) {
        emit(0xaf0f, 2);
        modrm(operand_reg(dst), src);
    } else if ((mov || add || sub || cmp) && operand_kind(src) == IMM && operand_kind(dst) == REG) {
        bool small = !mov && fits_byte(operand_value(src));
        emit(mov ? 0xc7 : small ? 0x83 : 0x81, 1);
        modrm(sub ? 5 : cmp ? 7 : 0, dst);
        emit(operand_value(src), small ? 1 : 4);
    } else if (mov && (operand_kind(src) == SLOT || operand_kind(src) == HANDLE || operand_kind(src) == INDIRECT) && operand_kind(dst) == REG) {
        emit(0x8b, 1);
        modrm(operand_reg(dst), src);
    } else if (operand_kind(src) == REG && ((operand_kind(dst) == REG && !mul)
                                  || (mov && (operand_kind(dst) == SLOT || operand_kind(dst) == INDIRECT)))) {
        emit(mov ? 0x89 : add ? 0x01 : sub ? 0x29 : cmp ? 0x39 : 0x85, 1);
        modrm(operand_reg(src), dst);
    } else fail(token_at(op), "invalid operands");
}


static void statement(bool first) {
    uint64_t op = word();
    if (take(':')) {
        if (!current) fail(token_at(op), "label outside section");
        if (!writing) {
            unsigned id = intern(op);
            struct item *s = &items[id];
            if (item_section(s) || item_external(s))
                fail(token_at(op), "duplicate or external definition");
            s->properties = item_with_section(s->properties, current);
            unsigned owner = current;
            struct section *section = &sections[owner];
            s->value = section->cursor;
        }
        return;
    }
    if (is(op, ".role")) {
        struct section *marker = &sections[ABI];
        if (!first) fail(token_at(op), "role must come first");
        else if (!is(word(), "program")) fail(token_at(op), "expected program role");
        else if (!writing) marker->size = 32;
        return;
    }
    if (is(op, ".globl") || is(op, ".extern")) {
        uint64_t name = word();
        if (writing) return;
        unsigned id = intern(name);
        struct item *s = &items[id];
        if (item_global(s) || item_external(s) ||
            (item_section(s) && is(op, ".extern")))
            fail(token_at(name), "conflicting declaration");
        if (is(op, ".extern")) s->properties = item_with_property(s->properties, 16);
        else s->properties = item_with_property(s->properties, 8);
        return;
    }
    bool directive = is(op, ".section");
    if (directive) op = word();
    for (unsigned i = TEXT; i <= BSS; ++i) {
        struct section *s = &sections[i];
        if (is(op, s->name)) {
            current = i;
            return;
        }
    }
    struct section *stack = &sections[STACK];
    if (directive) fail(token_at(op), "unknown section");
    else if (is(op, ".stack")) {
        unsigned n = number(STACK_LIMIT, 0);
        if (!n || n % 4096) fail(token_at(op), "stack size");
        else if (writing) store(stack->raw, n, 8);
        else if (stack->size) fail(token_at(op), "duplicate stack");
        else stack->size = 8;
    } else if (is(op, ".zero") && current >= RDATA && current <= BSS) {
        unsigned n = number(section_limit(), 0);
        emit(0, n);
    } else if (is(op, ".byte") && (current == RDATA || current == DATA)) {
        emit(number(255, 0), 1);
    } else if (is(op, ".quad") && (current == RDATA || current == DATA)) {
        if (letter(peek())) reference(word(), true);
        else emit(number((uint64_t)0-1, (uint64_t)1 << 63), 8);
    } else if (source[token_at(op)] == '.') fail(token_at(op), "unknown or misplaced directive");
    else instruction(op);
}

static void parse(void) {
    bool first = true;
    current = NONE;
    pos = 0;
    while (!error && pos < length) {
        if (peek() && peek() != 10 && peek() != '#') {
            statement(first);
            first = false;
        }
        if (take('#')) {
            while (pos < length && source[pos] != 10) {
                pos += 1;
            }
        }
        if (pos < length && !take(10)) fail(pos, "unexpected trailing input");
    }
}

static bool needs_coff_symbol(const struct item *s) {
    return item_global(s) || item_external(s) || item_addressed(s);
}
static bool needs_relocation(unsigned section, const struct item *target) {
    return section != TEXT || item_section(target) != TEXT || item_global(target);
}

static unsigned layout(void) {
    unsigned count = 0;
    unsigned nsyms = 0;
    unsigned strings = 4;
    for (unsigned i = TEXT; i <= BSS; ++i) {
        struct section *s = &sections[i];
        s->size = s->cursor;
        s->cursor = 0;
        if (s->size) {
            count = count + 1;
            s->index = count;
        }
    }
    if (!count) fail(pos, "empty object");
    struct section *stack = &sections[STACK];
    struct section *marker = &sections[ABI];
    struct section *code = &sections[TEXT];
    if (marker->size == 32 && !code->size) fail(pos, "program requires .text");
    if (stack->size) {
        count = count + 1;
        stack->index = count;
    }
    count = count + 1;
    marker->index = count;
    for (unsigned i = 0; i < symbol_count; ++i) {
        struct item *s = &items[i];
        if (!item_external(s) && !item_section(s)) fail(s->at, "undefined symbol");
        unsigned owner = item_section(s);
        struct section *section = &sections[owner];
        if (item_section(s) && s->value >= section->size)
            fail(s->at, "label outside section contents");
        if (needs_coff_symbol(s)) {
            s->index = nsyms;
            nsyms = nsyms + 1;
            if (s->len > 8) strings += s->len + 1;
        }
    }
    unsigned nrel = 0;
    for (unsigned i = 0; i < fixup_count; ++i) {
        unsigned row = SYMBOLS + i;
        struct item *p = &items[row];
        unsigned symbol = p->symbol;
        struct item *s = &items[symbol];
        if (item_section(p) == TEXT && item_address(p) &&
            (item_section(s) < RDATA || item_section(s) > BSS))
            fail(p->at, "expected data address");
        if (!item_address(p) && !item_external(s) && item_section(s) != TEXT)
            fail(p->at, "branch target outside .text");
        if (needs_relocation(item_section(p), s)) {
            unsigned owner = item_section(p);
            struct section *section = &sections[owner];
            section->relocations = section->relocations + 1;
            ++nrel;
        }
    }

    unsigned end = 20 + 40 * count;
    for (unsigned i = TEXT; i <= ABI; ++i) {
        struct section *s = &sections[i];
        if (!s->size || i == BSS) continue;
        s->raw = end;
        end += s->size;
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
        for (unsigned j = 0; j < 8; ++j) object[row+j] = coff_names[(i-TEXT)*8+j];
        store(row+16, s->size, 4);
        store(row+20, s->raw, 4);
        store(row+36, s->flags, 4);
        if (s->relocations) {
            store(row+24, end, 4);
            store(row+32, s->relocations, 2);
        }
        for (unsigned k = 0; k < fixup_count; ++k) {
            unsigned item = SYMBOLS + k;
            struct item *p = &items[item];
            if (item_section(p) != i) continue;
            unsigned symbol = p->symbol;
            struct item *target = &items[symbol];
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
    if (marker->size == 32) {
        for (unsigned i = 0; i < 32; ++i) object[marker->raw+i] = program_abi[i];
    } else {
        for (unsigned i = 0; i < 16; ++i) object[marker->raw+i] = abi[i];
    }
    store(pool, strings, 4);
    unsigned next = 4;
    for (unsigned i = 0; i < symbol_count; ++i) {
        struct item *s = &items[i];
        if (!needs_coff_symbol(s)) continue;
        unsigned row = table + 18 * s->index;
        unsigned dest = row;
        if (s->len > 8) {
            store(row+4, next, 4);
            dest = pool + next;
            next += s->len + 1;
        }
        for (unsigned j = 0; j < s->len; ++j) object[dest+j] = source[s->at+j];
        store(row+8, s->value, 4);
        unsigned owner = item_section(s);
        struct section *section = &sections[owner];
        store(row+12, section->index, 2);
        object[row+16] = item_global(s) || item_external(s) ? 2 : 3;
    }
    return pool + strings;
}


long have_input(void);
long have_output(void);
long have_log(void);
long read_byte(void);
long write_byte(long byte);
long write_log_byte(long byte);

static bool send(unsigned handle, const void *bytes, unsigned n) {
    const uint8_t *p = bytes;
    for (unsigned i = 0; i < n; ++i) {
        long status = handle == STREAM_OUTPUT ? write_byte(p[i]) : write_log_byte(p[i]);
        if (status) return false;
    }
    return true;
}
static bool message(unsigned handle, const void *bytes) {
    const uint8_t *p = bytes;
    unsigned n = 0;
    while (p[n]) ++n;
    return send(handle, p, n);
}
static bool decimal(unsigned handle, unsigned n) {
    unsigned i = 10;
    if (!n) {
        i = i - 1;
        digits[i] = '0';
    }
    while (n) {
        unsigned quotient = n / 10;
        unsigned remainder = n - quotient * 10;
        i = i - 1;
        digits[i] = '0' + remainder;
        n = quotient;
    }
    return send(handle, digits+i, 10-i);
}

long stream_main(void) {
    if (!have_input() || !have_output() || !have_log()) return 2;
    struct section *marker = &sections[ABI];
    marker->size = 16;
    long byte = read_byte();
    while (-1 < byte && !error) {
        if (!byte) fail(length, "zero byte in source");
        else if (length == SOURCE_SPACE) fail(length, "input limit");
        else {
            source[length] = byte;
            length += 1;
            byte = read_byte();
        }
    }
    if (byte < -1) fail(length, "read failed");
    parse();
    if (!error) {
        unsigned bytes = layout();
        if (!error && !send(STREAM_OUTPUT, object, bytes)) fail(length, "output full");
    }
    if (!error) return message(STREAM_LOG, "assembled\r\n") ? 0 : 2;
    unsigned line = 1;
    unsigned column = 1;
    for (unsigned i = 0; i < error_at; ++i) {
        if (source[i] == 10) {
            line = line + 1;
            column = 1;
        } else {
            column = column + 1;
        }
    }
    return message(STREAM_LOG, "line ") && decimal(STREAM_LOG, line) &&
           message(STREAM_LOG, ", column ") && decimal(STREAM_LOG, column) &&
           message(STREAM_LOG, ": ") && message(STREAM_LOG, error) &&
           message(STREAM_LOG, "\r\n") ? 1 : 2;
}

