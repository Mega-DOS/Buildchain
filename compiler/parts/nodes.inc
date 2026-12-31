
// Bounded per-function IR. Node zero propagates a failed parse. A node
// owns up to three operands. CALL stores its callee index in right[]
// and its physical source offset in other[].
static uint64_t op[NODES];
static uint64_t type[NODES];
static uint64_t arg[NODES];
static uint64_t right[NODES];
static uint64_t other[NODES];
static unsigned count;
static unsigned peak;
static unsigned depth;
static unsigned labels;

static unsigned node(unsigned kind, unsigned result, unsigned value) {
    if (count == NODES - 1) fail(start, "IR limit");
    if (error) return 0;
    count += 1;
    op[count] = kind;
    type[count] = result;
    arg[count] = value;
    right[count] = 0;
    other[count] = 0;
    return count;
}
static unsigned convert(unsigned id, unsigned target) {
    if (type[id] == target) return id;
    return node(CONVERT, target, id);
}
static unsigned binary(unsigned kind, unsigned a, unsigned b) {
    unsigned t = common(type[a], type[b]);
    unsigned left = convert(a, t);
    unsigned rhs = convert(b, t);
    unsigned id = node(kind, t, left);
    right[id] = rhs;
    return id;
}
static unsigned conditional(unsigned test, unsigned yes, unsigned no) {
    unsigned t = common(type[yes], type[no]);
    unsigned a = convert(yes, t);
    unsigned b = convert(no, t);
    unsigned id = node(SELECT, t, test);
    right[id] = a;
    other[id] = b;
    return id;
}
