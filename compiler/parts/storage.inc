
// Static record storage. Each row holds a borrowed name, struct tag
// index, extent (zero for a scalar) and explicit definition flag.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
static unsigned objects;
static unsigned bss_bytes;

static unsigned object_slot(unsigned at) {
    unsigned slot = 336;
    while (slot < objects * 4 + 336) {
        if (same(records[slot], at)) return slot;
        slot += 4;
    }
    return 0;
}

// Only the ordinal reaches emission. No user identifier can spell it.
static void object_label(unsigned slot) {
    emit(".B");
    decimal((slot - 336) / 4, false);
}
static void zeros(unsigned bytes) {
    emit(" .zero ");
    decimal(bytes, false);
    emit("\n");
}

static void object_definition(void) {
    unsigned tag = tag_index(name(), false);
    unsigned at = declarator();
    if (error) return;
    if (lookup(at) || enumerator(at)) fail(at, "object name conflict");
    unsigned extent = 0;
    if (take('[')) {
        if (token != NUMBER || !number) fail(start, "expected array extent");
        extent = number;
        need(NUMBER);
        need(']');
    }
    bool initialized = take('=');
    if (initialized) {
        need('{');
        if (token != '}') {
            if (token != NUMBER || number) fail(start, "expected zero initializer");
            need(NUMBER);
            if (token == ',') next();
        }
        need('}');
    }
    need(';');
    if (error) return;
    unsigned slot = object_slot(at);
    if (slot) {
        if (records[slot+1] != tag || records[slot+2] != extent) fail(at, "incompatible object");
        if (initialized && records[slot+3]) fail(at, "duplicate object");
        if (initialized) records[slot+3] = 1;
        return;
    }
    if (objects == 16) { fail(at, "object limit"); return; }
    unsigned count = extent ? extent : 1;
    unsigned size = records[tag*5+3];
    if (size > 4294967295u / count) { fail(at, "object size overflow"); return; }
    unsigned bytes = count * size;
    unsigned offset = padded(bss_bytes, records[tag*5+4], at);
    // The existing assembler and linker both cap BSS at 768 KiB.
    if (offset > 786432 || bytes > 786432 - offset) { fail(at, "storage limit"); return; }
    slot = 336 + 4 * objects;
    records[slot] = at;
    records[slot+1] = tag;
    records[slot+2] = extent;
    records[slot+3] = initialized;
    objects += 1;
    emit(".bss\n");
    if (offset > bss_bytes) zeros(offset - bss_bytes);
    object_label(slot);
    emit(":\n");
    zeros(bytes);
    emit(".text\n");
    bss_bytes = offset + bytes;
}

static unsigned address_node(unsigned slot, unsigned offset, unsigned at) {
    unsigned id = node('&', U64 + 1 + records[slot+1] + 32, at);
    if (id) {
        arg[id] = slot;
        right[id] = offset;
    }
    return id;
}

// Address a scalar or a checked, constant array element. &array
// would have pointer-to-array type and must not decay.
static unsigned address_of(void) {
    unsigned at = start;
    next();
    unsigned target = name();
    if (error) return 0;
    unsigned slot = object_slot(target);
    if (!slot || local_index(target)) { fail(target, "expected static object"); return 0; }
    unsigned offset = 0;
    if (records[slot+2]) {
        if (!take('[')) { fail(at, "unsupported array address"); return 0; }
        if (token != NUMBER || number >= records[slot+2]) {
            fail(start, "invalid array index");
            return 0;
        }
        offset = number * records[records[slot+1]*5+3];
        next();
        need(']');
    }
    return address_node(slot, offset, at);
}

static unsigned member_node(unsigned ptr, unsigned slot) {
    unsigned id = node('>', records[slot+2] & 63, start);
    if (id) {
        arg[id] = arg[ptr];
        right[id] = records[slot+1];
    }
    return id;
}

// One direct integer field through a typed record pointer parameter.
// Resolve the slot, offset and width before emission.
static unsigned member(unsigned ptr, bool writing) {
    unsigned t = type[ptr] & 63;
    if (op[ptr] != PARAM || t <= U64 + 32) {
        fail(start, "expected record pointer");
        return 0;
    }
    next();
    unsigned slot = find_field((t - U64 - 33) * 5, start);
    if (!slot) fail(start, "unknown field");
    if (error) return 0;
    if (writing && (type[ptr] >= 96 || records[slot+2] >= 64)) fail(start, "const field");
    t = records[slot+2] & 63;
    if (t < I32 || t > U64) fail(start, "unsupported field type");
    if (records[slot+1] > 2147483647) fail(start, "field offset limit");
    unsigned id = member_node(ptr, slot);
    need(NAME);
    return id;
}

static void store_member(unsigned dest, unsigned value, unsigned at) {
    value = convert(value, type[dest]);
    unsigned id = node('.', type[dest], at);
    if (id) {
        arg[id] = value;
        right[id] = dest;
    }
}
