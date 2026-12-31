
// Eight fixed value slots per function, including a possible parameter.
// Array elements are individually addressed, never exposed as pointers.
// Zero width denotes a scalar. Ready values 1 and 2 distinguish stores
// before a loop from stores that can be skipped on a zero-trip path.
static uint64_t local_names[9];
static uint64_t base_slot[9];
static uint64_t width[9];
static uint64_t cell_type[9];
static uint64_t ready[9];

static unsigned local_index(unsigned at) {
    for (unsigned i = 1; i <= body[0].locals; ++i) {
        if (same(local_names[i], at)) return i;
    }
    return 0;
}

static unsigned declare_local(unsigned t, unsigned at, unsigned size) {
    struct function_ir *f = &body[0];
    if (local_index(at) || (params[f->symbol] && same(f->formal, at))) fail(at, "duplicate local");
    unsigned cells = size ? size : 1;
    if (cells > 8 - f->slots) fail(at, "local limit");
    if (error) return 0;
    unsigned index = f->locals + 1;
    f->locals = index;
    local_names[index] = at;
    width[index] = size;
    base_slot[index] = f->slots + 1;
    for (unsigned i = 0; i < cells; ++i) {
        f->slots = f->slots + 1;
        cell_type[f->slots] = t;
        ready[f->slots] = 0;
    }
    return base_slot[index];
}

static unsigned element(unsigned index) {
    unsigned cell = base_slot[index];
    if (width[index]) {
        // This path can run at maximum expression depth. Consume both
        // delimiters here so next() runs directly in the element frame.
        if (token != '[') fail(start, "expected array index");
        next();
        if (token != NUMBER || number >= width[index]) fail(start, "invalid array index");
        if (error) return 0;
        cell += number;
        next();
        if (token != ']') fail(start, "expected closing bracket");
        next();
    }
    return cell;
}

static unsigned load_local(unsigned cell, unsigned at) {
    if (!ready[cell]) fail(at, "uninitialized local");
    unsigned id = node(LOCAL, cell_type[cell], at);
    if (id) arg[id] = cell;
    return id;
}

static void store_local(unsigned cell, unsigned value, unsigned at) {
    unsigned t = cell_type[cell];
    unsigned converted = convert(value, t);
    unsigned id = node('=', t, at);
    if (id) {
        arg[id] = converted;
        right[id] = cell;
    }
}
