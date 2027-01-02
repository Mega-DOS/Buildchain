
static void describe(unsigned t) {
    if (t == NONE) report("void");
    else if (t == BOOL) report("bool");
    else if (t == CHAR) report("char");
    else if (t == I8) report("signed char");
    else if (t == U8) report("unsigned char");
    else if (t == I16) report("short");
    else if (t == U16) report("unsigned short");
    else if (t == I32) report("int");
    else if (t == U32) report("unsigned");
    else if (t == I64) report("long");
    else if (t == U64) report("unsigned long");
    else if (t >= 128) report("enum");
    else if (t == CHAR + 96) report("const char *");
    else if (t == CHAR + 32) report("char *");
    else if (t >= 96) report("const record *");
    else if (t >= 32) report("record *");
    else report("record");
}

static void describe_parameters(uint64_t types, bool abi) {
    if (!types) report("none");
    while (types) {
        if (abi) report("INTEGER");
        else describe(types & 255);
        types = types >> 8;
        if (types) report(",");
    }
}

static void record_call(unsigned current, unsigned id) {
    unsigned fn = right[id];
    if (internal_linkage[fn]) referenced[fn] = 1;
    report("source-call ");
    symbol(current, true);
    report(" ");
    symbol(fn, true);
    report("\r\n");
    if (linkage[fn] == DEFINED || linkage[fn] == EXPORTED) return;
    // Native AS resolves a declared-static call to a later local label.
    // External declarations retain their exact reviewed import behavior.
    if (linkage[fn] == DECLARED && internal_linkage[fn]) return;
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
    describe_parameters(params[fn], false);
    report(" result=");
    describe(results[fn]);
    report("\r\n");
}

static void finalize_references(void) {
    for (unsigned fn = 1; fn <= unit[0].signatures; ++fn) {
        if (referenced[fn] && internal_linkage[fn] && linkage[fn] == DECLARED) {
            fail(names[fn], "undefined static function");
            return;
        }
    }
}

static void generate(const struct function_ir *f) {
    unsigned current = f->symbol;
    // A helper's object carries its own export and no invented entry.
    if (linkage[current] == EXPORTED) {
        emit(".globl ");
        symbol(current, false);
        emit("\n");
    }
    // Every binary node and each saved call operand can hold one word.
    unsigned live = f->slots;
    unsigned slots = live;
    for (unsigned i = 1; i <= f->count; ++i) {
        if (op[i] == '+' || op[i] == '-' || op[i] == '*' || op[i] == '/' || op[i] == '%'
            || comparison_operation(op[i]) || op[i] == OP_SHIFT_LEFT
            || op[i] == OP_SHIFT_RIGHT || op[i] == OP_BIT_AND)
            slots += 1;
        if (op[i] == '[') slots += 1;
        if (op[i] == ':') slots += 1;
        if (op[i] == '.') slots += 1;
        if (op[i] == ',' && other[i] < 5) slots += 1;
        if (op[i] == CALL) record_call(current, i);
    }
    unsigned frame = (slots + 1) / 2 * 16;
    report("function ");
    symbol(current, true);
    report(" expression=");
    describe(f->expression_type);
    report(" frame=");
    decimal(frame, true);
    report(" result=");
    if (results[current] == NONE) report("none");
    else report("INTEGER");
    report(" argument=");
    describe_parameters(params[current], true);
    report(" helpers=0\r\n");
    symbol(current, false);
    emit(":\n pushq %rbp\n movq %rsp, %rbp\n subq $");
    decimal(frame, false);
    emit(", %rsp\n");
    uint64_t types = params[current];
    for (unsigned i = 1; i <= f->parameters; ++i) {
        emit(" movq ");
        argument_register(i);
        emit(", %rax\n");
        // A bool parameter arrives in the low byte. Only conversions *to* bool
        // test the whole source value for nonzero.
        if ((types & 255) == BOOL) emit(" movzbq %al, %rax\n");
        else canonical(value_type(types & 255));
        emit(" movq %rax, ");
        slot(i);
        emit("\n");
        types = types >> 8;
    }
    lower_statements(f);
    if (results[current] != NONE) lower(f->root, live);
    emit(" leave\n retq\n");
    emit_strings(f);
}
