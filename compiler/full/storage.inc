
// Static record storage. Each row holds a borrowed name, struct tag
// index, extent (zero for a scalar) and flags. Bits 0 and 1 denote an
// explicit definition and const storage. Higher bits identify block scope.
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

// Keep enum tags for declaration checks. Loads, stores and addresses
// use the same unsigned int representation as enum function arguments.
static unsigned object_value(unsigned slot, unsigned column) {
    if (column == 1) return value_type(records[slot+1]);
    return records[slot+column];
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

static void zero_initializer(void) {
    if (token != NUMBER || number) fail(start, "expected zero initializer");
    need(NUMBER);
}

// A missing array bound is resolved only after a nonempty list.
static unsigned zero_list(unsigned extent, bool infer, bool record) {
    unsigned count = 0;
    while (!error && token != '}') {
        // {0} covers the whole aggregate. Further unbraced zeroes
        // could belong to the same record, so never infer a row per zero.
        if (record && count) fail(start, "expected braced record");
        if (!infer && count == extent) fail(start, "too many initializers");
        zero_initializer();
        count += 1;
        if (!take(',')) { need('}'); return infer ? count : extent; }
    }
    if (infer && !count) fail(start, "expected initializer");
    need('}');
    return infer ? count : extent;
}

static unsigned data_bytes;

// The scanner has already validated every escape. Both string literals
// and writable character arrays consume the same decoded bytes here.
static unsigned string_bytes(unsigned i) {
    unsigned count = 0;
    while (workspace[i] != 34 && !error) {
        unsigned c = workspace[i];
        i += 1;
        if (c == 92) {
            c = workspace[i];
            i += 1;
            if (c == 'n') c = 10;
            else if (c == 'r') c = 13;
            else if (c == 't') c = 9;
            else if (octal_digit(c)) {
                c = c - '0';
                for (unsigned n = 1; n < 3 && octal_digit(workspace[i]); ++n) {
                    c = 8 * c + workspace[i] - '0';
                    i += 1;
                }
            }
        }
        emit(" .byte ");
        decimal(c, false);
        emit("\n");
        count += 1;
    }
    return count;
}

static bool byte_type(unsigned t) { return t == CHAR || t == I8 || t == U8; }

static unsigned string_initializer(unsigned extent) {
    unsigned at = start;
    unsigned count = 0;
    if (token != 34) fail(start, "expected string");
    while (!error && token == 34) {
        count += string_bytes(start + 1);
        next();
    }
    if (!extent) extent = count + 1;
    if (count > extent) fail(at, "string too long");
    if (extent > count) zeros(extent - count);
    return extent;
}

// Fields are initialized in declaration order. A forward designator may
// skip any prefix. Fill skipped members, padding and the tail with zeroes.
static void record_initializer(unsigned row) {
    unsigned field = records[row+1];
    unsigned written = 0;
    bool more = true;
    while (more && !error && token != '}') {
        if (take('.')) {
            unsigned slot = find_field(row, start);
            if (!slot) fail(start, "unknown field");
            if (slot < field) fail(start, "out of order initializer");
            field = slot;
            need(NAME);
            need('=');
        }
        if (field == records[row+2]) fail(start, "too many initializers");
        if (error) return;
        unsigned extent = records[field+2] >> 8;
        unsigned t = records[field+2] & 63;
        bool string = extent && byte_type(t);
        if (string) {
            unsigned offset = records[field+1];
            if (offset > written) zeros(offset - written);
            written = offset + string_initializer(extent);
        } else zero_initializer();
        field += 3;
        more = take(',');
        // An unbraced zero may have initialized just the first scalar
        // of a nested aggregate. Only a designator or } ends it safely.
        if (more && token != '.' && token != '}' && !string) {
            if (extent || (t > U64 && t < 32 && records[(t-U64-1)*5+1] >= 80))
                fail(start, "expected braced member");
        }
    }
    need('}');
    if (written < records[row+3]) zeros(records[row+3] - written);
}

static unsigned record_list(unsigned row, unsigned extent) {
    unsigned count = 0;
    bool more = true;
    while (more && !error && token != '}') {
        if (extent && count == extent) fail(start, "too many initializers");
        need('{');
        record_initializer(row);
        count += 1;
        more = take(',');
    }
    need('}');
    if (extent > count) zeros((extent - count) * records[row+3]);
    return extent ? extent : count;
}

static unsigned object_size(unsigned base) {
    base = value_type(base);
    if (base > U64 && base < 32) return records[(base-U64-1)*5+3];
    if (base > U64) return 8;
    return base <= U8 ? 1 : base <= U16 ? 2 : base <= U32 ? 4 : 8;
}

static unsigned object_bytes(unsigned at) {
    unsigned index = local_index(at);
    if (index) {
        unsigned count = width[index] ? width[index] : 1;
        return count * object_size(cell_type[base_slot[index]]);
    }
    unsigned slot = object_slot(at);
    if (!slot) { fail(at, "unknown object"); return 0; }
    unsigned extent = object_value(slot, 2);
    return object_size(object_value(slot, 1)) * (extent ? extent : 1);
}

static unsigned object_alignment(unsigned base) {
    if (base > U64 && base < 32) return records[(base-U64-1)*5+4];
    return object_size(base);
}

static void object_row(unsigned base, unsigned at, unsigned extent, bool initialized) {
    unsigned slot = 336 + 4 * objects;
    records[slot] = at;
    records[slot+1] = base;
    records[slot+2] = extent;
    records[slot+3] = initialized;
    objects += 1;
}

// Initialized storage and BSS have independent native section limits.
static void initialized_data(unsigned base, unsigned at, unsigned extent, bool array) {
    if (object_slot(at)) fail(at, "initialized redeclaration");
    unsigned offset = padded(data_bytes, object_alignment(base), at);
    emit(".data\n");
    if (offset > data_bytes) zeros(offset - data_bytes);
    object_label(336 + 4 * objects);
    emit(":\n");
    if (byte_type(base)) extent = string_initializer(extent);
    else if (array) extent = record_list((base-U64-1)*5, extent);
    else record_initializer((base-U64-1)*5);
    need(';');
    if (error) return;
    unsigned count = extent ? extent : 1;
    if (offset > 131072 || object_size(base) > (131072 - offset) / count) {
        fail(at, "data limit");
        return;
    }
    data_bytes = offset + object_size(base) * count;
    object_row(base, at, extent, true);
    emit(".text\n");
}

static void zero_storage(unsigned base, unsigned at, unsigned extent, bool initialized) {
    unsigned slot = object_slot(at);
    if (slot) {
        if (records[slot+1] != base || object_value(slot, 2) != extent)
            fail(at, "incompatible object");
        if (initialized && records[slot+3]) fail(at, "duplicate object");
        if (initialized) records[slot+3] = 1;
        return;
    }
    unsigned count = extent ? extent : 1;
    unsigned size = object_size(base);
    if (size > 4294967295u / count) { fail(at, "object size overflow"); return; }
    unsigned bytes = count * size;
    unsigned offset = padded(bss_bytes, object_alignment(base), at);
    if (offset > STORAGE || bytes > STORAGE - offset) { fail(at, "storage limit"); return; }
    emit(".bss\n");
    if (offset > bss_bytes) zeros(offset - bss_bytes);
    object_label(336 + 4 * objects);
    emit(":\n");
    zeros(bytes);
    emit(".text\n");
    bss_bytes = offset + bytes;
    object_row(base, at, extent, initialized);
}

static void object_definition(unsigned base, unsigned at) {
    if (lookup(at) || enumerator(at)) fail(at, "object name conflict");
    bool array = take('[');
    unsigned extent = 0;
    if (array) {
        if (token != ']') extent = array_extent();
        need(']');
    }
    if (array && base <= U64 && !byte_type(base) && base != U32 && base != U64)
        fail(at, "unsupported static array");
    if (!array && base <= U16) fail(at, "unsupported static scalar");
    if (objects == (object_capacity ? object_capacity : 16) && !object_slot(at))
        fail(at, "object limit");
    if (error) return;
    bool initialized = take('=');
    if (initialized) {
        bool record = base > U64 && base < 32;
        if (array && byte_type(base) && token == 34) {
            initialized_data(base, at, extent, true);
            return;
        }
        if (array || record || token == '{') {
            need('{');
            if (record && (array ? token == '{' : token == '.' || token == 34)) {
                initialized_data(base, at, extent, array);
                return;
            }
            if (array) extent = zero_list(extent, !extent, record);
            else zero_list(1, false, false);
        } else zero_initializer();
    } else if (array && !extent) fail(start, "expected initializer");
    need(';');
    if (!error) zero_storage(base, at, extent, initialized);
}

static bool static_in_scope(unsigned at) {
    unsigned slot = object_slot(at);
    return slot && (records[slot+3] >> 2) == scope_depth + 1;
}

// The label and storage outlive the block. Retire only the borrowed
// name when its scope closes. SPACE is outside every source spelling.
static void close_static_scope(void) {
    for (unsigned i = 0; i < objects; ++i) {
        unsigned slot = 336 + 4 * i;
        if ((records[slot+3] >> 2) == scope_depth + 1) records[slot] = SPACE;
    }
}

static void block_static(void) {
    bool qualified = accept("const");
    unsigned base = integer();
    unsigned at = declarator();
    if (token != '[') fail(start, "expected static array");
    if (local_index(at) || object_slot(at)) fail(at, "duplicate local");
    if (error) return;
    object_definition(base, at);
    if (error) return;
    unsigned flags = 336 + 4 * (objects - 1) + 3;
    records[flags] = records[flags] + (qualified ? 2 : 0) + (scope_depth + 1) * 4;
}

static unsigned address_node(unsigned slot, unsigned offset, unsigned at) {
    unsigned t = object_value(slot, 1) + (object_value(slot, 3) & 2 ? 96 : 32);
    unsigned id = node('&', t, at);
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
    // The stored value may itself be a pointer to const. Its declared
    // type retains the distinction between char * and const char *.
    unsigned id = load_address(address_node(slot, 0, at), at);
    if (id) type[id] = object_value(slot, 1);
    return id;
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

// Scalar fields load directly. Array fields first form a pointer to
// their first element and retain the bound for an immediate subscript.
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
    bool qualified = pointer >= 96 || (records[slot+2] & 64);
    if (writing && qualified) fail(start, "const field");
    t = records[slot+2] & 63;
    if (t > U64 || (t > U8 && t < I32)) fail(start, "unsupported field type");
    if (records[slot+1] > 2147483647) fail(start, "field offset limit");
    unsigned id = member_node(ptr, slot);
    need(NAME);
    if (error || !(records[slot+2] >> 8)) return id;
    op[id] = 'M';
    type[id] = t + 32 + (qualified ? 64 : 0);
    if (!take('[')) {
        if (writing) fail(origin[id], "expected array index");
        return id;
    }
    unsigned index = expression(1);
    need(']');
    id = indexed_node(id, index, records[slot+2] >> 8, origin[id]);
    return writing ? id : load_address(id, origin[id]);
}

static void store_member(unsigned dest, unsigned value, unsigned at) {
    unsigned t = op[dest] == '[' ? type[dest] - 32 : type[dest];
    value = convert(value, t);
    unsigned id = node(op[dest] == '[' ? ':' : '.', t, at);
    if (id) {
        arg[id] = value;
        right[id] = dest;
    }
}
