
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

static unsigned object_value(unsigned slot, unsigned column) { return records[slot+column]; }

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

static void object_definition(unsigned base, unsigned at) {
    if (lookup(at) || enumerator(at)) fail(at, "object name conflict");
    unsigned extent = 0;
    if (take('[')) {
        if (token != NUMBER || !number) fail(start, "expected array extent");
        extent = number;
        need(NUMBER);
        need(']');
    }
    if (extent && base <= U64 && base != CHAR && base != I8 && base != U8 &&
        base != U32 && base != U64)
        fail(at, "unsupported static array");
    if (!extent && base <= U16) fail(at, "unsupported static scalar");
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
        if (object_value(slot, 1) != base || object_value(slot, 2) != extent)
            fail(at, "incompatible object");
        if (initialized && records[slot+3]) fail(at, "duplicate object");
        if (initialized) records[slot+3] = 1;
        return;
    }
    if (objects == (object_capacity ? object_capacity : 16)) {
        fail(at, "object limit");
        return;
    }
    unsigned count = extent ? extent : 1;
    unsigned size = base > U64 && base < 32 ? records[(base-U64-1)*5+3]
                    : base > U64 ? 8 : base <= U8 ? 1 : base <= U16 ? 2
                    : base <= U32 ? 4 : 8;
    if (size > 4294967295u / count) { fail(at, "object size overflow"); return; }
    unsigned bytes = count * size;
    unsigned offset = padded(bss_bytes, base > U64 && base < 32
                             ? records[(base-U64-1)*5+4] : size, at);
    // The existing assembler and linker both cap BSS at 768 KiB.
    if (offset > 786432 || bytes > 786432 - offset) { fail(at, "storage limit"); return; }
    slot = 336 + 4 * objects;
    records[slot] = at;
    records[slot+1] = base;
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
    unsigned id = node('&', object_value(slot, 1) + 32, at);
    if (id) {
        arg[id] = slot;
        right[id] = offset;
    }
    return id;
}

static unsigned load_address(unsigned ptr, unsigned at) {
    unsigned pointer = type[ptr];
    unsigned base = pointer >= 96 ? pointer - 96 : pointer >= 32 ? pointer - 32 : NONE;
    unsigned id = node('@', base, at);
    if (id) arg[id] = ptr;
    return id;
}

static unsigned load_object(unsigned slot, unsigned at) {
    return load_address(address_node(slot, 0, at), at);
}

static void store_object(unsigned slot, unsigned value, unsigned at) {
    value = convert(value, object_value(slot, 1));
    unsigned id = node(':', object_value(slot, 1), at);
    if (id) {
        arg[id] = value;
        right[id] = address_node(slot, 0, at);
    }
}

static unsigned indexed_node(unsigned ptr, unsigned index, unsigned extent, unsigned at);

static void store_object_element(unsigned slot, unsigned index, unsigned value) {
    unsigned at = origin[index];
    unsigned t = object_value(slot, 1);
    if (!object_value(slot, 2)) fail(at, "expected array");
    if (t != CHAR && t != U8 && t != I8 && t != U32 && t != U64)
        fail(at, "unsupported array store");
    unsigned address = address_node(slot, 0, at);
    address = indexed_node(address, index, object_value(slot, 2), at);
    value = convert(value, t);
    unsigned id = node(':', t, at);
    if (id) {
        arg[id] = value;
        right[id] = address;
    }
}

// One typed address row owns base, dynamic index and byte scale. Record
// elements remain addresses for a following member or load operation.
// Constant object indexes are checked here.
static unsigned indexed_node(unsigned ptr, unsigned index, unsigned extent, unsigned at) {
    unsigned base = type[ptr] >= 96 ? type[ptr] - 96 : type[ptr] >= 32 ? type[ptr] - 32 : NONE;
    bool record = base > U64 && base < 32;
    if (!record && base != CHAR && base != I8 && base != U8 && base != U32 && base != U64)
        fail(at, "unsupported array pointer");
    if (type[index] > U64) fail(origin[index], "pointer used as index");
    if (extent && op[index] == LITERAL && arg[index] >= extent)
        fail(origin[index], "invalid array index");
    index = convert(index, U64);
    unsigned scale = record ? records[(base-U64-1)*5+3]
                     : base == U64 ? 8 : base == U32 ? 4 : 1;
    unsigned id = node('[', type[ptr], at);
    if (id) {
        arg[id] = ptr;
        right[id] = index;
        other[id] = scale;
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
    if (object_value(slot, 2)) {
        if (!take('[')) { fail(at, "unsupported array address"); return 0; }
        if (token != NUMBER || number >= object_value(slot, 2)) {
            fail(start, "invalid array index");
            return 0;
        }
        unsigned t = object_value(slot, 1);
        offset = number * (t > U64 && t < 32 ? records[(t-U64-1)*5+3]
                           : t > U64 ? 8 : t <= U8 ? 1 : t <= U16 ? 2
                           : t <= U32 ? 4 : 8);
        next();
        need(']');
    }
    return address_node(slot, offset, at);
}

static unsigned member_node(unsigned ptr, unsigned slot) {
    unsigned id = node('>', records[slot+2] & 63, start);
    if (id) {
        arg[id] = ptr;
        right[id] = records[slot+1];
    }
    return id;
}

// One direct integer field through a typed record pointer parameter.
// Resolve the slot, offset and width before emission.
static unsigned member(unsigned ptr, bool writing) {
    unsigned pointer = type[ptr];
    unsigned t = pointer >= 96 ? pointer - 96 : pointer >= 32 ? pointer - 32 : NONE;
    if (t <= U64 || t >= 32) {
        fail(start, "expected record pointer");
        return 0;
    }
    next();
    unsigned slot = find_field((t - U64 - 1) * 5, start);
    if (!slot) fail(start, "unknown field");
    if (error) return 0;
    if (writing && (type[ptr] >= 96 || records[slot+2] >= 64)) fail(start, "const field");
    t = records[slot+2] & 63;
    if (t > U64 || (t > U8 && t < I32)) fail(start, "unsupported field type");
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
