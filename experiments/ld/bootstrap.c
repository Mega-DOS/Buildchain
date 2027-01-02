// experiments/ld/bootstrap.c | Complete Stage 0 replacement-LD source.
// This file is deliberately self-contained: the guest compiler has no
// preprocessor. The pure linker core below is byte-identical to ld.c.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
typedef unsigned char uint8_t;
typedef unsigned long uint64_t;
typedef int int32_t;
typedef long int64_t;

enum { INT32_MIN = -2147483647 - 1, INT32_MAX = 2147483647,
       LIMIT = 128*1024, BSS_LIMIT = 768*1024, STACK_LIMIT = 256*1024,
       SYMBOLS = 1024, SITES = 4096, MEMBERS = 4,
       BASE = 0x40000000, TEXT = 0x1000, PREFIX = 12,
       PE = 192, OPT = PE + 24, TABLE = OPT + 240,
       STREAM_OUTPUT = 2, STREAM_LOG = 3 };
static uint8_t obj[LIMIT];
static uint8_t image[LIMIT + 4096];
static uint8_t digits[20];
static unsigned length;
static unsigned output;

enum kind { CODE, CONST, DATA, ZERO, STACK, ABI };
struct section {
    char name[9]; // Eight COFF bytes plus a local terminator.
    unsigned attributes;
    unsigned size, raw, fixups, count, rva, file;
};
// In AS order. The optional stack request and final ABI marker get no RVAs.
static struct section sections[] = {
    {.name = ".text",  0x60300020}, {.name = ".rdata", 0x40400040}, {.name = ".data", 0xc0400040},
    {.name = ".bss",   0xc0400080}, {.name = ".mdstack", 0x00100800}, {.name = ".mdabi", 0x00100800}
};
static struct section *by_index[ABI+2]; // COFF section indices start at one.
static unsigned origin;
static unsigned inputs;
// Spec 04 A2, schema 1. ABI 0, AMD64, LP64, System V, program only.
// No flags or additional CPU, runtime or loader requirements.
static const uint8_t program_abi[] = {
    77,101,103,97,45,68,79,83, 1,0,32,0, 0,0,100,134,
    1,1,1,0, 0,0,0,0, 0,0,0,0, 0,0,0,0
};
struct symbol { unsigned name, len, address, provider; };
static struct symbol symbols[SYMBOLS];

static unsigned align(unsigned n, unsigned step) { return (n + step - 1) & ~(step - 1); }
static bool equal(const uint8_t *a, const void *b, unsigned n) {
    const uint8_t *p = b;
    for (unsigned i = 0; i < n; ++i) if (a[i] != p[i]) return false;
    return true;
}
static unsigned u16(unsigned i) { return obj[i] | obj[i+1] << 8; }
static unsigned u32(unsigned i) { return u16(i) | u16(i+2) << 16; }
static uint64_t u64(unsigned i) { return u32(i) | (uint64_t)u32(i+4) << 32; }
static void write_le(unsigned i, uint64_t v, unsigned n) {
    for (unsigned j = 0; j < n; ++j) image[i+j] = v >> (8*j);
}
static void copy(unsigned i, const void *bytes, unsigned n) {
    const uint8_t *p = bytes;
    for (unsigned j = 0; j < n; ++j) image[i+j] = p[j];
}

static const char *read_sections(unsigned count, unsigned table) {
    // This experiment accepts AS's canonical, contiguous raw data, then
    // contiguous relocations, symbols and strings, with no overlapping rows.
    unsigned next = 0, cursor = origin + 20 + count*40;
    if (cursor > table) return "truncated sections";
    for (unsigned i = 1; i <= count; ++i) {
        unsigned row = origin + 20 + (i-1)*40;
        while (next <= ABI && !equal(obj+row, sections[next].name, 8)) ++next;
        if (next > ABI || (i == 1 && next != CODE) || (i == count) != (next == ABI))
            return "unexpected section";
        struct section *s = by_index[i] = &sections[next];
        s->size = u32(row+16);
        s->raw = u32(row+20);
        s->fixups = u32(row+24);
        s->count = u16(row+32);
        unsigned limit = next == ZERO ? BSS_LIMIT : LIMIT;
        if (u64(row+8) || u32(row+28) || u16(row+34) || u32(row+36) != s->attributes ||
            !s->size || s->size > limit || (!s->count && s->fixups)) return "section fields";
        if (next == ZERO) {
            if (s->raw || s->count) return "BSS payload";
        } else {
            if (s->raw != cursor-origin || s->size > table-cursor) return "section extent";
            s->raw = cursor;
            cursor += s->size;
        }
        ++next;
    }
    struct section *tag = &sections[ABI];
    // Only raw single-object links support the role-less seed format.
    // Require the full target record before resolving any direct input.
    if (inputs == 1 && tag->size != 32) {
        if (tag->size != 16 || tag->count || !equal(obj+tag->raw, "MD0-SYSV-LP64-NR", 16))
            return "ABI marker";
    } else {
        if (tag->size != 32 || tag->count) return "program ABI";
        if (obj[tag->raw+18] != 1) return "program role";
        if (!equal(obj+tag->raw, program_abi, 32)) return "program ABI";
    }
    struct section *stack = &sections[STACK];
    if (stack->size && (stack->size != 8 || stack->count)) return "stack size";
    unsigned sites = 0;
    for (unsigned i = 1; i < count; ++i) {
        struct section *s = by_index[i];
        if (!s->count) continue;
        sites += s->count;
        if (sites > SITES || s->fixups != cursor-origin || s->count > (table-cursor)/10)
            return "relocation extent";
        s->fixups = cursor;
        cursor += 10*s->count;
    }
    return cursor == table ? nullptr : "unexpected COFF bytes";
}

static const char *layout(unsigned count, uint64_t stack) {
    // The DOS stub, ABI record and PE header follow Core's ABI 0 upload
    // profile. No imports, symbols, optional directories or base fixups.
    static const uint8_t dos[] = {0x4d,0x5a,0xa0,0,1,0,0,0,4,0,16,0,255,255,6,0,0,1};
    static const uint8_t message[] =
        "\x0e\x1f\xba\x0e\0\xb4\x09\xcd\x21\xb8\x01\x4c\xcd\x21"
        "This program requires Mega-DOS.\r\nYour DOS is insufficiently Mega.\r\n$";
    copy(0, dos, sizeof dos);
    image[24] = 64;
    image[60] = PE;
    copy(64, message, sizeof message - 1);
    copy(PE-32, program_abi, 32);
    copy(PE, "PE\0\0\x64\x86", 6);
    image[PE+6] = count;
    write_le(PE+20, 0x002200f0, 4);
    write_le(OPT, 0x20b, 2);
    write_le(OPT+16, TEXT, 4);
    write_le(OPT+20, TEXT, 4);
    write_le(OPT+24, BASE, 8);
    write_le(OPT+32, 4096, 4);
    write_le(OPT+36, 512, 4);
    write_le(OPT+68, 0x444d, 2);
    write_le(OPT+72, stack, 8);
    write_le(OPT+80, stack, 8);

    output = align(TABLE + count*40, 512);
    write_le(OPT+60, output, 4);
    // LIMIT, BSS_LIMIT and the four-section bound cap this fixed-base image;
    // each checked addition below keeps the selected profile in 32-bit RVAs.
    unsigned rva = TEXT, data_bytes = 0;
    for (unsigned i = 1; i <= count; ++i) {
        struct section *s = by_index[i];
        unsigned row = TABLE + 40*(i-1);
        unsigned prefix = s == sections ? PREFIX : 0;
        unsigned size = s->size + prefix;
        unsigned raw = s == &sections[ZERO] ? 0 : align(size, 512);
        if (raw > sizeof image - output) return "image limit";
        copy(row, s->name, 8);
        write_le(row+8, size, 4);
        write_le(row+12, rva, 4);
        write_le(row+16, raw, 4);
        write_le(row+20, raw ? output : 0, 4);
        write_le(row+36, s->attributes & ~0x00f00000u, 4); // Remove object alignment.
        s->file = output + prefix;
        s->rva = rva + prefix;
        // MDL0 copies each contribution separately after aggregate layout.
        if (raw && inputs <= 1) copy(s->file, obj+s->raw, s->size);
        if (prefix) write_le(OPT+4, raw, 4);
        else data_bytes += raw;
        rva += align(size, 4096);
        output += raw;
    }
    write_le(OPT+8, data_bytes, 4);
    write_le(OPT+12, sections[ZERO].size, 4);
    write_le(OPT+56, rva, 4);
    return nullptr;
}

// Validate names before echoing any part of the input on the operator log.
static bool valid_name(const struct symbol *s) {
    for (unsigned i = 0; i < s->len; ++i) {
        uint8_t c = obj[s->name+i];
        if (c == '_' || c == '.' || (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z')) continue;
        if (!i || c < '0' || c > '9') return false;
    }
    return s->len != 0;
}

// Error context lives until the diagnostic is written. Only refer to a
// validated symbol and a known section, even for a malformed relocation.
static const struct symbol *culprit;
static const struct section *where;
static unsigned site;
static const char *range;
static int64_t value;
static unsigned ordinal;
static unsigned conflict;
static unsigned first;
static unsigned entry;
static unsigned bound;
static uint64_t files[4];
static uint64_t rvas[4];

static bool same_name(const struct symbol *a, const struct symbol *b) {
    return a->len == b->len && equal(obj+a->name, obj+b->name, a->len);
}

static const char *read_symbols(unsigned table, unsigned section_count, unsigned symbol_count) {
    unsigned strings = table + 18*symbol_count;
    if (bound - strings < 4 || u32(strings) != bound - strings) return "string table";
    unsigned next = strings + 4;
    for (unsigned i = 0; i < symbol_count; ++i) {
        unsigned row = table + i*18, offset = u32(row+8), section = u16(row+12);
        unsigned storage = obj[row+16];
        unsigned slot = first + i;
        struct symbol *s = &symbols[slot];
        if (u16(row+14) || obj[row+17] || (storage != 2 && storage != 3))
            return "symbol class";
        if (u32(row)) {
            s->name = row;
            while (s->len < 8 && obj[row+s->len]) ++s->len;
            for (unsigned k = s->len; k < 8; ++k) if (obj[row+k]) return "symbol padding";
        } else {
            if (u32(row+4) != next - strings) return "symbol name offset";
            s->name = next;
            while (next < bound && obj[next]) ++next;
            s->len = next - s->name;
            if (next == bound || s->len <= 8 || s->len > 127) return "long symbol";
            ++next;
        }
        if (!valid_name(s)) return "invalid symbol name";
        culprit = s;
        for (unsigned j = first; j < slot; ++j)
            if (same_name(s, &symbols[j])) return "duplicate name";
        if (!section) {
            if (storage != 2 || offset) return "external symbol";
            culprit = nullptr;
            continue; // An unused declaration creates no demand.
        }
        if (section > section_count || offset >= by_index[section]->size) return "symbol extent";
        s->address = BASE + by_index[section]->rva + offset;
        if (storage == 2) s->provider = ordinal;
        if ((storage == 2 || inputs == 1) && s->len == 12 && equal(obj+s->name, "program_main", 12)) {
            if (section != 1 || storage != 2) return "wrong entry";
            entry = s->address;
        }
        culprit = nullptr;
    }
    if (next != bound) return "trailing strings";
    return nullptr;
}

static const char *resolve(void) {
    // All members are valid. Exports must be unique among earlier
    // providers. Imports can use a provider anywhere. Local symbols
    // already have addresses and never participate in this search.
    for (unsigned i = 0; i < first; ++i) {
        struct symbol *s = &symbols[i];
        unsigned limit = first;
        if (s->provider) limit = i;
        else if (s->address) continue;
        for (unsigned j = 0; j < limit; ++j) {
            struct symbol *other = &symbols[j];
            if (!other->provider || !same_name(s, other)) continue;
            if (s->provider) {
                ordinal = s->provider;
                conflict = other->provider;
                culprit = s;
                return "duplicate definition";
            }
            // A declaration without a provider fails only on use.
            s->address = other->address;
        }
    }
    if (!entry) return "missing program_main";
    // The monitor supplies aligned RSP and the MDLP pair in RDI/RSI.
    // CALL preserves both arguments. INT 80 returns all of RAX. UD2
    // catches an unexpected return. Pad to AS's four-byte alignment.
    unsigned start = files[CODE] - PREFIX;
    image[start] = 0xe8;
    write_le(start+1, entry - (BASE + TEXT + 5), 4);
    copy(start+5, "\xcd\x80\x0f\x0b\xcc\xcc\xcc", 7);
    return nullptr;
}

// Interpret the eight object bytes as a signed addend. Unsigned
// addition wraps by definition. A negative addend must lower the VA,
// while a nonnegative one must never lower it.
static bool addr64(uint64_t target, uint64_t addend, uint64_t *result) {
    *result = target + addend;
    return addend >> 63 ? *result < target : *result >= target;
}

static const char *patch(unsigned section_count, unsigned symbol_count, bool apply) {
    for (unsigned i = 1; i <= section_count; ++i) {
        struct section *s = by_index[i];
        unsigned end = 0;
        for (unsigned k = 0; k < s->count; ++k) {
            unsigned row = s->fixups + 10*k, at = u32(row), index = u32(row+4);
            unsigned width = i == 1 ? 4 : 8;
            where = s;
            site = at;
            unsigned slot = index < symbol_count ? first + index : 0;
            culprit = index < symbol_count ? &symbols[slot] : nullptr;
            if (u16(row+8) != (i == 1 ? 4u : 1u)) return "relocation kind";
            if (at < end || at > s->size || width > s->size-at) return "relocation site";
            end = at + width;
            if (!culprit) return "symbol index";
            if (!apply) continue;
            unsigned target = culprit->address;
            if (!target) return "unresolved symbol";
            if (i == 1) {
                int64_t p = BASE + s->rva + at;
                value = (int64_t)target + (int32_t)u32(s->raw+at) - (p+4);
                if (value < INT32_MIN || value > INT32_MAX) {
                    range = " [-2147483648,2147483647] value=";
                    return "REL32 range";
                }
                write_le(s->file+at, value, 4);
            } else {
                uint64_t result;
                if (!addr64(target, u64(s->raw+at), &result)) {
                    // At this fixed base, only a negative result can fail.
                    value = (int64_t)result;
                    range = " [0,18446744073709551615] value=";
                    return "ADDR64 range";
                }
                write_le(s->file+at, result, 8);
            }
        }
    }
    where = nullptr;
    culprit = nullptr;
    return nullptr;
}

// Index all four slots from zero. Sort only the index by length and
// unsigned bytes. Report the original one-based position on each pass.
static uint64_t starts[MEMBERS];
static uint64_t sizes[MEMBERS];
static uint64_t order[MEMBERS];

static bool before(unsigned a, unsigned b) {
    if (sizes[a] != sizes[b]) return sizes[a] < sizes[b];
    for (unsigned i = 0; i < sizes[a]; ++i) {
        unsigned x = obj[starts[a]+i], y = obj[starts[b]+i];
        if (x != y) return x < y;
    }
    return false;
}

static const char *collect(void) {
    if (length < 4 || !equal(obj, "MDL0", 4)) {
        inputs = 1;
        order[0] = 0;
        sizes[0] = length;
        return nullptr;
    }
    if (length < 8) return "MDL0 header";
    inputs = u32(4);
    if (inputs < 2 || inputs > MEMBERS) return "MDL0 count";
    unsigned cursor = 8;
    for (unsigned i = 0; i < inputs; ++i) {
        ordinal = i+1;
        if (length-cursor < 4) return "member length";
        unsigned n = u32(cursor);
        cursor += 4;
        if (!n || n > length-cursor) return "member extent";
        starts[i] = cursor;
        sizes[i] = n;
        cursor += n;
        unsigned j = i;
        while (j && before(i, order[j-1])) {
            order[j] = order[j-1];
            j = j-1;
        }
        order[j] = i;
    }
    ordinal = 0;
    return cursor == length ? nullptr : "MDL0 trailing bytes";
}

// Reuse the one-object section table. Pass 0 checks aggregate budgets.
// Pass 1 places contributions and validates symbols and relocations
// in every member. Only after binding does pass 2 apply the fixups.
static uint64_t extent[4];
static unsigned sites_used;
static unsigned request;

static const char *member(unsigned pass, unsigned index) {
    ordinal = index+1;
    origin = starts[index];
    unsigned n = sizes[index];
    bound = origin + n;
    if (n < 20 || u16(origin) != 0x8664 || u32(origin+4) || u32(origin+16))
        return "AMD64 COFF header";
    unsigned count = u16(origin+2), table = u32(origin+8), names = u32(origin+12);
    if (count < 2 || count > ABI+1 || table > n || names > SYMBOLS-first || names*18 > n-table)
        return "object bounds";
    table += origin;
    for (unsigned i = CODE; i <= ABI; ++i) {
        struct section *s = &sections[i];
        s->size = 0;
        s->count = 0;
    }
    const char *why = read_sections(count, table);
    if (why) return why;
    unsigned payload = count-1;
    if (sections[STACK].size) {
        --payload;
        uint64_t stack = u64(sections[STACK].raw);
        if (!stack || stack > STACK_LIMIT || stack % 4096) return "stack size";
        if (request && request != stack) return "conflicting stack";
        request = stack;
    }
    for (unsigned i = CODE; i <= ZERO; ++i) {
        struct section *s = &sections[i];
        if (!s->size) continue;
        unsigned at = align(extent[i], i == CODE ? 4 : 8);
        extent[i] = at + s->size;
        if (!pass) {
            if (extent[i] > (i == ZERO ? BSS_LIMIT : LIMIT)) return "section limit";
            sites_used += s->count;
            if (sites_used > SITES) return "relocation limit";
        } else {
            s->rva = rvas[i]+at;
            s->file = files[i]+at;
            if (pass == 1 && inputs > 1 && i != ZERO) copy(s->file, obj+s->raw, s->size);
        }
    }
    if (pass == 1) why = read_symbols(table, payload, names);
    if (pass && !why) why = patch(payload, names, pass == 2);
    first += names;
    return why;
}

static const char *combined_layout(void) {
    unsigned count = 0;
    for (unsigned i = CODE; i <= ZERO; ++i) {
        struct section *s = &sections[i];
        if (extent[i]) {
            ++count;
            struct section *placed = by_index[count] = s;
            placed->size = extent[i];
        }
    }
    const char *why = layout(count, request ? request : 16384);
    for (unsigned i = CODE; i <= ZERO; ++i) {
        files[i] = sections[i].file;
        rvas[i] = sections[i].rva;
    }
    return why;
}

static const char *link_object(void) {
    const char *why = collect();
    if (why) return why;
    for (unsigned pass = 0; pass < 3; ++pass) {
        first = 0;
        for (unsigned i = CODE; i <= ZERO; ++i) extent[i] = 0;
        for (unsigned j = 0; j < inputs; ++j) {
            why = member(pass, order[j]);
            if (why) return why;
        }
        ordinal = 0;
        if (!pass) why = combined_layout();
        if (pass == 1) why = resolve();
        if (why) return why;
    }
    return nullptr;
}

long have_input(void);
long have_output(void);
long have_log(void);
long read_byte(void);
long write_byte(long byte);
long write_log_byte(long byte);

// Divide without relying on hardware division, which keeps the bootstrap
// compiler and assembler contracts small and makes signed diagnostics exact.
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

static bool send(unsigned handle, const void *bytes, unsigned n) {
    const uint8_t *p = bytes;
    for (unsigned at = 0; at < n; ++at) {
        long byte = p[at];
        long status = 0;
        if (handle == STREAM_OUTPUT) status = write_byte(byte);
        else status = write_log_byte(byte);
        if (status) return false;
    }
    return true;
}

static bool text(unsigned handle, const void *bytes) {
    const uint8_t *p = bytes;
    unsigned n = 0;
    while (p[n]) ++n;
    return send(handle, p, n);
}

static bool number(unsigned handle, int64_t v) {
    unsigned at = 20;
    uint64_t magnitude = v < 0 ? 0-(uint64_t)v : (uint64_t)v;
    if (!magnitude) {
        at = at - 1;
        digits[at] = '0';
    }
    while (magnitude) {
        uint64_t remainder = 0;
        magnitude = divide10(magnitude, &remainder);
        at = at - 1;
        digits[at] = '0' + remainder;
    }
    if (v < 0) {
        at = at - 1;
        digits[at] = '-';
    }
    return send(handle, digits+at, 20-at);
}

static bool report(unsigned handle, const char *why) {
    if (!text(handle, why ? why : "linked")) return false;
    if (ordinal && inputs > 1 && (!text(handle, " input ") || !number(handle, ordinal))) return false;
    if (conflict && (!text(handle, " and input ") || !number(handle, conflict))) return false;
    if (where && (!text(handle, " OBJECT ") || !text(handle, where->name) ||
                  !text(handle, "+") || !number(handle, site))) return false;
    if (culprit && (!text(handle, " ") ||
                    !send(handle, obj+culprit->name, culprit->len))) return false;
    if (range && (!text(handle, range) || !number(handle, value))) return false;
    return text(handle, "\r\n");
}

// One byte per call is intentionally simple. The stream runtime reports EOF
// as -1 and every read failure as a smaller value.
long stream_main(void) {
    if (!have_input() || !have_output() || !have_log()) return 2;
    const char *why = nullptr;
    long byte = read_byte();
    while (-1 < byte && !why) {
        if (length == LIMIT) why = "object limit";
        else {
            obj[length] = byte;
            length += 1;
            byte = read_byte();
        }
    }
    if (byte < -1) why = "read failed";
    if (!why) why = link_object();
    if (!why && !send(STREAM_OUTPUT, image, output)) why = "output full";
    if (!report(STREAM_LOG, why)) return 2;
    return why ? 1 : 0;
}

