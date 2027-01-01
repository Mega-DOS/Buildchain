
// Structures and enums share one tag namespace and one wide array.
// Each tag row holds name, first member, end, size and alignment.
// Struct ranges are word offsets starting at 80 (name, offset, type).
// Enum ranges index 64 words at 272. Sixteen four-word object rows
// follow at 336. All ranges are half-open. Names borrow the input.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
static uint64_t records[16 * 5 + 64 * 3 + 64 + 16 * 4];
static unsigned tags;
static unsigned fields;
static unsigned constants;

static unsigned find_tag(unsigned at) {
    for (unsigned i = 0; i < tags; ++i) {
        if (same(records[i*5], at)) return i;
    }
    return 16;
}

static unsigned tag_index(unsigned at, bool enumeration) {
    if (error) return 0;
    unsigned index = find_tag(at);
    if (index == 16) fail(at, "unknown tag");
    else if ((records[index*5+1] < 80) != enumeration) fail(at, "wrong tag kind");
    return index;
}

static unsigned find_field(unsigned row, unsigned at) {
    unsigned i = records[row+1];
    while (i < records[row+2]) {
        if (same(records[i], at)) return i;
        i += 3;
    }
    return 0;
}

// Nested records can grow geometrically even with a short source.
// All byte offsets and the final padded size must fit an unsigned word.
static unsigned padded(unsigned size, unsigned alignment, unsigned at) {
    unsigned rem = size % alignment;
    if (!rem) return size;
    unsigned extra = alignment - rem;
    if (size > 4294967295u - extra) {
        fail(at, "record size limit");
        return 0;
    }
    return size + extra;
}

// Base types 1..U64 are canonical integers. The next 16 name tags.
// Add 32 for a pointer and 64 for const on the base (never the pointer).
static void field(unsigned row, unsigned base, bool qualified) {
    bool pointer = take('*');
    unsigned at = name();
    if (error) return;
    if (find_field(row, at)) fail(at, "duplicate field");
    if (fields == 64) fail(at, "field limit");
    if (error) return;
    unsigned size = 8;
    unsigned alignment = 8;
    if (!pointer && base > U64) {
        unsigned nested = (base - U64 - 1) * 5;
        if (nested == row) { fail(at, "incomplete record"); return; }
        size = records[nested+3];
        alignment = records[nested+4];
    } else if (!pointer) {
        size = base <= U8 ? 1 : base <= U16 ? 2 : base <= U32 ? 4 : 8;
        alignment = size;
    }
    unsigned offset = padded(records[row+3], alignment, at);
    if (size > 4294967295u - offset) fail(at, "record size limit");
    if (error) return;
    unsigned slot = records[row+2];
    records[slot] = at;
    records[slot+1] = offset;
    records[slot+2] = base + (pointer ? 32 : 0) + (qualified ? 64 : 0);
    fields += 1;
    records[row+2] = slot + 3;
    records[row+3] = offset + size;
    if (alignment > records[row+4]) records[row+4] = alignment;
}

static void record_definition(void) {
    unsigned tag = name();
    if (error) return;
    if (find_tag(tag) != 16) fail(tag, "duplicate tag");
    if (tags == 16) fail(tag, "tag limit");
    need('{');
    if (token == '}') fail(start, "empty record");
    if (error) return;
    unsigned row = tags * 5;
    tags += 1;
    records[row] = tag;
    records[row+1] = 16 * 5 + fields * 3;
    records[row+2] = records[row+1];
    records[row+3] = 0;
    records[row+4] = 1;
    while (!error && token != '}') {
        bool qualified = accept("const");
        unsigned base = NONE;
        if (accept("struct")) base = U64 + 1 + tag_index(name(), false);
        else if (accept("enum")) base = U64 + 1 + tag_index(name(), true);
        else base = integer();
        if (error) return;
        field(row, base, qualified);
        while (!error && take(',')) { field(row, base, qualified); }
        need(';');
    }
    if (error) return;
    records[row+3] = padded(records[row+3], records[row+4], start);
    need('}');
    need(';');
}

// Resolve the query before lowering. A single size_t literal carries
// the result and original operator position into the existing IR.
static unsigned layout_query(void) {
    unsigned at = start;
    unsigned column = word("sizeof") ? 3 : word("alignof") ? 4 : 0;
    next();
    need('(');
    bool enumeration = column && accept("enum");
    if (!enumeration) keyword("struct");
    // Inline the kind check here to keep the deepest query within
    // the same fixed stack bound as an ordinary name lookup.
    unsigned slot = find_tag(start) * 5;
    if (slot == 16 * 5) fail(start, "unknown tag");
    else if ((records[slot+1] < 80) != enumeration) fail(start, "wrong tag kind");
    need(NAME);
    if (error) return 0;
    if (column) slot += column;
    else {
        need(',');
        if (error) return 0;
        slot = find_field(slot, start);
        if (!slot) fail(start, "unknown field");
        need(NAME);
        slot += 1;
    }
    need(')');
    unsigned id = node(LITERAL, U64, at);
    if (id) arg[id] = records[slot];
    return id;
}
