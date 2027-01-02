
// Fixed value slots per function, starting with its parameters.
// Array elements are individually addressed, never exposed as pointers.
// Zero width denotes a scalar. Ready value one is unconditional. A larger
// value names the loop opener whose zero-trip path can skip the store.
enum { LOCAL_LIMIT = 16 };
static uint64_t local_names[LOCAL_LIMIT + 1];
static uint64_t base_slot[LOCAL_LIMIT + 1];
static uint64_t width[LOCAL_LIMIT + 1];
static uint64_t cell_type[LOCAL_LIMIT + 1];
static uint64_t ready[LOCAL_LIMIT + 1];

static void leave_scope(void) {
    struct function_ir *f = &body[0];
    unsigned keep = 0;
    unsigned i = 0;
    unsigned end = 0;
    if (!scope_depth) return;
    scope_depth = scope_depth - 1;
    keep = scope_base[scope_depth];
    active_slots = scope_slots[scope_depth];
    end = f->locals;
    f->locals = keep;
    i = keep + 1;
    while (i <= end) {
        local_names[i] = 0;
        base_slot[i] = 0;
        width[i] = 0;
        i += 1;
    }
}

static unsigned local_index(unsigned at) {
    for (unsigned i = 1; i <= body[0].locals; ++i) {
        if (same(local_names[i], at)) return i;
    }
    return 0;
}

static bool static_in_scope(unsigned at);

static unsigned declare_local(unsigned t, unsigned at, unsigned size) {
    struct function_ir *f = &body[0];
    if (local_index(at) || static_in_scope(at)) fail(at, "duplicate local");
    unsigned cells = size ? size : 1;
    if (cells > LOCAL_LIMIT - active_slots) fail(at, "local limit");
    if (error) return 0;
    unsigned index = f->locals + 1;
    f->locals = index;
    local_names[index] = at;
    width[index] = size;
    base_slot[index] = active_slots + 1;
    for (unsigned i = 0; i < cells; ++i) {
        active_slots += 1;
        cell_type[active_slots] = t;
        ready[active_slots] = 0;
    }
    if (active_slots > f->slots) f->slots = active_slots;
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
    unsigned id = node(cell <= body[0].parameters ? PARAM : LOCAL, cell_type[cell], at);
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
