
static void describe(unsigned t) {
    if (t == BOOL) report("bool");
    else if (t == CHAR) report("char");
    else if (t == I8) report("signed char");
    else if (t == U8) report("unsigned char");
    else if (t == I16) report("short");
    else if (t == U16) report("unsigned short");
    else if (t == I32) report("int");
    else if (t == U32) report("unsigned");
    else if (t == I64) report("long");
    else if (t == U64) report("unsigned long");
}

static void record_call(unsigned current, unsigned id) {
    unsigned fn = right[id];
    report("source-call ");
    symbol(current, true);
    report(" ");
    symbol(fn, true);
    report("\r\n");
    if (linkage[fn] == DEFINED || linkage[fn] == EXPORTED) return;
    // AS wants exactly one declaration, and an unused C prototype
    // must not create an undefined COFF symbol.
    if (linkage[fn] == DECLARED) {
        emit(".extern ");
        symbol(fn, false);
        emit("\n");
        linkage[fn] = IMPORTED;
    }
    report("external ");
    symbol(fn, true);
    report(" byte=");
    decimal(origin[id], true);
    report(" argument=");
    if (arg[id]) describe(type[arg[id]]);
    else report("none");
    report(" result=");
    describe(type[id]);
    report("\r\n");
}

static void generate(const struct function_ir *f) {
    unsigned current = f->symbol;
    // A helper's object carries its own export and no invented entry.
    if (linkage[current] == EXPORTED) {
        emit(".globl ");
        symbol(current, false);
        emit("\n");
    }
    // Every binary node can hold at most one pending word. Reserve that
    // conservative bound for the function, plus one slot for its parameter.
    unsigned live = f->slots;
    unsigned slots = live;
    for (unsigned i = 1; i <= f->count; ++i) {
        if (op[i] == '+' || op[i] == '-' || op[i] == '*' || op[i] == '<') slots += 1;
        if (op[i] == CALL) record_call(current, i);
    }
    unsigned frame = (slots + 1) / 2 * 16;
    report("function ");
    symbol(current, true);
    report(" expression=");
    describe(f->expression_type);
    report(" frame=");
    decimal(frame, true);
    report(" result=INTEGER argument=");
    if (params[current]) report("INTEGER");
    else report("none");
    report(" helpers=0\r\n");
    symbol(current, false);
    emit(":\n pushq %rbp\n movq %rsp, %rbp\n subq $");
    decimal(frame, false);
    emit(", %rsp\n");
    if (params[current]) {
        emit(" movq %rdi, %rax\n");
        // A bool parameter arrives in DIL. Only conversions *to* bool
        // test the whole source value for nonzero.
        if (params[current] == BOOL) emit(" movzbq %al, %rax\n");
        else canonical(params[current]);
        emit(" movq %rax, -8(%rbp)\n");
    }
    lower_statements(f);
    lower(f->root, live);
    emit(" leave\n retq\n");
}
