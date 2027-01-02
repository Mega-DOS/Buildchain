
// The live prefix 1..body[0].count belongs to one function. Every row
// has an operation, resolved type and physical source byte. CALL.arg is
// zero, one converted operand or the last comma row of an argument list.
// CALL.right selects the signature. CALL.other marks a standalone call.
// SELECT uses all three operands. Slot zero is read-only failure state.
static uint8_t op[NODES];
static uint8_t type[NODES];
static uint64_t origin[NODES];
static uint64_t arg[NODES];
static uint64_t right[NODES];
static uint64_t other[NODES];
static unsigned depth;

static void release_function(void) {
    struct function_ir *f = &body[0];
    f->symbol = 0;
    f->parameters = 0;
    f->count = 0;
    f->expression_type = NONE;
    f->root = 0;
    f->locals = 0;
    f->slots = 0;
    active_slots = 0;
    depth = 0;
    scope_depth = 0;
    control_depth = 0;
}

static unsigned node(unsigned kind, unsigned result, unsigned at) {
    struct function_ir *f = &body[0];
    if (f->count == NODES - 1) fail(at, "IR limit");
    if (error) return 0;
    unsigned id = f->count + 1;
    f->count = id;
    op[id] = kind;
    type[id] = result;
    origin[id] = at;
    arg[id] = 0;
    right[id] = 0;
    other[id] = 0;
    return id;
}
static unsigned convert(unsigned id, unsigned target) {
    if (!id || type[id] == target) return id;
    // Integer zero and adding const to the same pointee are the only
    // implicit pointer conversions here. Never erase a tag or drop const.
    if (target > U64) {
        if (type[id] + 64 != target && !(op[id] == LITERAL && !arg[id])) {
            fail(origin[id], "incompatible pointer");
            return 0;
        }
    } else if (type[id] > U64) {
        fail(origin[id], "pointer used as integer");
        return 0;
    }
    unsigned result = node(CONVERT, target, origin[id]);
    if (result) arg[result] = id;
    return result;
}
// Signature bytes 128..143 retain enum tag identity. Expressions and
// the integer calling convention use the target's unsigned int type.
static unsigned value_type(unsigned t) {
    return t >= 128 ? U32 : t;
}
static unsigned call(unsigned at, unsigned fn, unsigned input) {
    unsigned id = node(CALL, value_type(results[fn]), at);
    if (id) {
        arg[id] = input;
        right[id] = fn;
    }
    return id;
}
static unsigned alternatives(unsigned at, unsigned yes, unsigned no) {
    // Pointer codes rank above integers and qualified pointers above
    // unqualified ones. convert checks equal pointees or a literal zero.
    unsigned t = common(type[yes], type[no]);
    yes = convert(yes, t);
    no = convert(no, t);
    unsigned id = node(SELECT, t, at);
    if (id) {
        right[id] = yes;
        other[id] = no;
    }
    return id;
}
