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

static unsigned expression(unsigned min);

// File-scope bounds use the ordinary precedence parser and enum lookup.
// Fold its temporary rows in dependency order, checking each operation
// before it can wrap. No runtime expression can become a bound.
static unsigned extent_value(unsigned id) {
    unsigned kind = op[id];
    if (kind == LITERAL) return arg[id];
    if (kind == CONVERT) return arg[arg[id]];
    if (kind != '+' && kind != '-' && kind != '*') {
        fail(origin[id], "expected array extent");
        return 0;
    }
    unsigned a = arg[arg[id]];
    unsigned b = arg[right[id]];
    if ((kind == '+' && a > 4294967295u - b) ||
        (kind == '-' && a < b) ||
        (kind == '*' && b && a > 4294967295u / b)) {
        fail(origin[id], "array extent overflow");
        return 0;
    }
    return kind == '+' ? a + b : kind == '-' ? a - b : a * b;
}

static unsigned array_extent(void) {
    unsigned at = start;
    if (token == ']') fail(at, "expected array extent");
    unsigned first = body[0].count + 1;
    unsigned root = expression(1);
    for (unsigned i = first; i <= root && !error; ++i) arg[i] = extent_value(i);
    unsigned extent = arg[root];
    if (!extent) fail(at, "expected array extent");
    body[0].count = first - 1;
    return extent;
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
    uint64_t extent = 0;
    if (take('[')) {
        unsigned count = array_extent();
        need(']');
        if (error) return;
        if (size > 4294967295u / count) { fail(at, "record size limit"); return; }
        extent = count;
        size = size * count;
    }
    unsigned offset = padded(records[row+3], alignment, at);
    if (size > 4294967295u - offset) fail(at, "record size limit");
    if (error) return;
    unsigned slot = records[row+2];
    records[slot] = at;
    records[slot+1] = offset;
    // Keep the field type in the low byte. A nonzero upper word is
    // the array extent, so scalar field and ABI checks stay exact.
    records[slot+2] = (extent << 8) + base + (pointer ? 32 : 0) + (qualified ? 64 : 0);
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

static unsigned object_bytes(unsigned at);

// Resolve the query before lowering. A single size_t literal carries
// the result and original operator position into the existing IR.
static unsigned layout_query(void) {
    unsigned at = start;
    unsigned column = word("sizeof") ? 3 : word("alignof") ? 4 : 0;
    next();
    bool parenthesized = take('(');
    if (column == 3 && token == NAME && !word("enum") && !word("struct")) {
        unsigned size = object_bytes(name());
        if (parenthesized) need(')');
        unsigned id = node(LITERAL, U64, at);
        if (id) arg[id] = size;
        return id;
    }
    if (!parenthesized) fail(start, "unexpected token");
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
