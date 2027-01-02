
// AMD64. Every expression leaves its type's canonical value in RAX.
// Each live left operand gets a fixed slot, so RSP stays aligned at calls.
static void symbol(unsigned index, bool log) {
    unsigned at = index * 32;
    unsigned n = spellings[at];
    for (unsigned i = 0; i < n; ++i) put(spellings[at+1+i], log);
}
static void canonical(unsigned t) {
    if (t == CHAR) t = I8;
    if (t == BOOL) emit(" testq %rax, %rax\n setne %al\n movzbq %al, %rax\n");
    if (t == I8) emit(" addq $128, %rax\n");
    if (t == I8 || t == U8) emit(" movzbq %al, %rax\n");
    if (t == I8) emit(" subq $128, %rax\n");
    if (t == I16) emit(" addq $32768, %rax\n");
    if (t == I16 || t == U16) emit(" shlq $48, %rax\n shrq $48, %rax\n");
    if (t == I16) emit(" subq $32768, %rax\n");
    if (t == I32) emit(" movslq %eax, %rax\n");
    if (t == U32) emit(" movl %eax, %eax\n");
}
static void label(unsigned index) {
    emit(".L");
    decimal(index, false);
}
static void slot(unsigned index) {
    emit("-");
    decimal(index * 8, false);
    emit("(%rbp)");
}
static void immediate(unsigned value) {
    // AS accepts signed 32-bit immediates. Zero-extend a high word.
    emit(" movq $");
    if (value > 2147483647) {
        emit("-");
        decimal(0u - value, false);
        emit(", %rax\n movl %eax, %eax\n");
    } else {
        decimal(value, false);
        emit(", %rax\n");
    }
}

static void argument_register(unsigned n) {
    if (n == 1) emit("%rdi");
    else if (n == 2) emit("%rsi");
    else if (n == 3) emit("%rdx");
    else if (n == 4) emit("%rcx");
    else emit("%r8");
}

// RDI already holds argument one. Pop the other fixed slots in order.
// Load the optional fifth literal last, after all nested calls.
static void load_arguments(unsigned list, unsigned live) {
    unsigned n = other[list];
    for (unsigned i = 2; i <= n && i < 5; ++i) {
        emit(" movq ");
        slot(live);
        live = live - 1;
        emit(", ");
        argument_register(i);
        emit("\n");
    }
    if (n == 5) {
        emit(" movq $");
        decimal(arg[right[list]], false);
        emit(", %r8\n");
    }
}

static void lower(unsigned id, unsigned live);

static void member_address(unsigned id, unsigned live) {
    lower(arg[id], live);
    if (right[id]) {
        emit(" addq $");
        decimal(right[id], false);
        emit(", %rax\n");
    }
    emit(" movq %rax, %rcx\n");
}

static void scale_index(unsigned scale) {
    if (scale == 4) emit(" shlq $2, %rax\n");
    else if (scale == 8) emit(" shlq $3, %rax\n");
    else if (scale == 16) emit(" shlq $4, %rax\n");
    else if (scale > 1) {
        emit(" movq %rax, %rcx\n");
        immediate(scale);
        emit(" imulq %rcx, %rax\n");
    }
}

static void lower(unsigned id, unsigned live) {
    if (error) return;
    if (depth == DEPTH) {
        fail(origin[id], "expression depth");
        return;
    }
    depth += 1;
    unsigned kind = op[id];
    unsigned a = arg[id];
    unsigned b = right[id];
    unsigned t = type[id];
    if (kind == LITERAL) immediate(a);
    else if (kind == 34) {
        emit(" leaq ");
        label(a);
        emit("(%rip), %rax\n");
    }
    else if (kind == '{') {
        immediate(b);
        emit(" shlq $32, %rax\n movq %rax, %rcx\n");
        immediate(a);
        emit(" addq %rcx, %rax\n");
    }
    else if (kind == '&') {
        emit(" leaq ");
        object_label(a);
        emit("(%rip), %rax\n");
        if (b) {
            emit(" addq $");
            decimal(b, false);
            emit(", %rax\n");
        }
    } else if (kind == '@') {
        lower(a, live);
        emit(" movq %rax, %rcx\n");
        if (t <= U8) emit(" movzbq (%rcx), %rax\n");
        else if (t <= U32) emit(" movl (%rcx), %eax\n");
        else emit(" movq (%rcx), %rax\n");
        canonical(t);
    } else if (kind == '>') {
        member_address(id, live);
        if (t <= U8) emit(" movzbq (%rcx), %rax\n");
        else if (t <= U32) emit(" movl (%rcx), %eax\n");
        else emit(" movq (%rcx), %rax\n");
        canonical(t);
    } else if (kind == '!') {
        lower(a, live);
        emit(" testq %rax, %rax\n sete %al\n movzbq %al, %rax\n");
    }
    else if (kind == PARAM || kind == LOCAL) {
        emit(" movq ");
        slot(a);
        emit(", %rax\n");
    } else if (kind == '[') {
        lower(a, live);
        emit(" movq %rax, ");
        slot(live+1);
        emit("\n");
        lower(b, live+1);
        scale_index(other[id]);
        emit(" movq %rax, %rcx\n movq ");
        slot(live+1);
        emit(", %rax\n addq %rcx, %rax\n");
    }
    else if (kind == CALL) {
        if (a) {
            // Evaluate right to left. Protect each computed word across
            // earlier arguments, including calls that use every register.
            while (op[a] == ',') {
                if (other[a] < 5) {
                    lower(right[a], live);
                    live += 1;
                    emit(" movq %rax, ");
                    slot(live);
                    emit("\n");
                }
                a = arg[a];
            }
            lower(a, live);
            emit(" movq %rax, %rdi\n");
            if (op[arg[id]] == ',') load_arguments(arg[id], live);
        }
        emit(" call ");
        symbol(b, false);
        emit("\n");
        // Only AL is defined for a bool result. Ignore any high bits.
        if (t == BOOL) emit(" movzbq %al, %rax\n");
        else canonical(t);
    } else if (logical_operation(kind)) {
        struct translation *u = &unit[0];
        unsigned done = u->labels;
        u->labels = done + 2;
        lower(a, live);
        emit(" testq %rax, %rax\n");
        emit(kind == OP_LOGICAL_AND ? " je " : " jne ");
        label(done);
        emit("\n");
        lower(b, live);
        emit(" testq %rax, %rax\n setne %al\n movzbq %al, %rax\n jmp ");
        label(done+1);
        emit("\n");
        label(done);
        emit(":\n");
        immediate(kind == OP_LOGICAL_OR);
        label(done+1);
        emit(":\n");
    } else if (kind == SELECT) {
        struct translation *u = &unit[0];
        unsigned first = u->labels;
        u->labels = first + 2;
        lower(a, live);
        emit(" testq %rax, %rax\n je ");
        label(first);
        emit("\n");
        lower(b, live);
        emit(" jmp ");
        label(first+1);
        emit("\n");
        label(first);
        emit(":\n");
        lower(other[id], live);
        label(first+1);
        emit(":\n");
    } else if (kind == CONVERT || kind == NEGATE) {
        lower(a, live);
        if (kind == NEGATE) emit(" negq %rax\n");
        canonical(t);
    } else {
        lower(a, live);
        emit(" movq %rax, ");
        slot(live+1);
        emit("\n");
        lower(b, live+1);
        emit(" movq %rax, %rcx\n movq ");
        slot(live+1);
        emit(", %rax\n");
        if (kind == '+') emit(" addq %rcx, %rax\n");
        else if (kind == '-') emit(" subq %rcx, %rax\n");
        else if (kind == '*') emit(" imulq %rcx, %rax\n");
        else if (kind == '/' || kind == '%') {
            emit(" movq $0, %rdx\n divl %ecx\n");
            if (kind == '%') emit(" movl %edx, %eax\n");
        }
        else if (kind == OP_SHIFT_LEFT) emit(" shlq %cl, %rax\n");
        else if (kind == OP_SHIFT_RIGHT) emit(" shrq %cl, %rax\n");
        else if (kind == OP_BIT_AND) emit(" andq %rcx, %rax\n");
        else if (comparison_operation(kind)) {
            emit(" cmpq %rcx, %rax\n");
            bool u = type[a] == U32 || type[a] == U64;
            if (kind == OP_EQUAL) emit(" sete %al\n");
            else if (kind == OP_NOT_EQUAL) emit(" setne %al\n");
            else if (kind == OP_LESS) emit(u ? " setb %al\n" : " setl %al\n");
            else if (kind == OP_GREATER) emit(u ? " seta %al\n" : " setg %al\n");
            else if (kind == OP_LESS_EQUAL) emit(u ? " setbe %al\n" : " setle %al\n");
            else emit(u ? " setae %al\n" : " setge %al\n");
            emit(" movzbq %al, %rax\n");
        }
        else fail(origin[id], "unknown IR node");
        canonical(t);
    }
    depth = depth - 1;
}

static void emit_strings(const struct function_ir *f) {
    bool section = false;
    for (unsigned id = 1; id <= f->count; ++id) {
        if (op[id] == 34) {
            if (!section) {
                emit(".section .rdata\n");
                section = true;
            }
            label(arg[id]);
            emit(":\n");
            unsigned i = origin[id] + 1;
            while (workspace[i] != 34) {
                unsigned c = workspace[i];
                i += 1;
                if (c == 92) {
                    c = workspace[i];
                    i += 1;
                    if (c == 'n') c = 10;
                    else if (c == 'r') c = 13;
                    else if (c == 't') c = 9;
                    else if (c == '0') c = 0;
                }
                emit(" .byte ");
                decimal(c, false);
                emit("\n");
            }
            emit(" .byte 0\n");
        }
    }
    if (section) emit(".text\n");
}

static void lower_statements(const struct function_ir *f) {
    struct translation *u = &unit[0];
    for (unsigned i = 1; i <= f->count; ++i) {
        if (op[i] == CALL && type[i] == NONE) {
            lower(i, f->slots);
        } else if (op[i] == '=') {
            lower(arg[i], f->slots);
            emit(" movq %rax, ");
            slot(right[i]);
            emit("\n");
        } else if (op[i] == '.') {
            lower(arg[i], f->slots);
            emit(" movq %rax, ");
            slot(f->slots+1);
            emit("\n");
            member_address(right[i], f->slots+1);
            emit(" movq ");
            slot(f->slots+1);
            emit(", %rax\n");
            if (type[i] <= U8) emit(" movb %al, (%rcx)\n");
            else if (type[i] <= U32) emit(" movl %eax, (%rcx)\n");
            else emit(" movq %rax, (%rcx)\n");
        } else if (op[i] == ':') {
            lower(arg[i], f->slots);
            emit(" movq %rax, ");
            slot(f->slots+1);
            emit("\n");
            lower(right[i], f->slots+1);
            emit(" movq %rax, %rcx\n movq ");
            slot(f->slots+1);
            emit(", %rax\n");
            if (type[i] <= U8) emit(" movb %al, (%rcx)\n");
            else if (type[i] <= U32) emit(" movl %eax, (%rcx)\n");
            else emit(" movq %rax, (%rcx)\n");
        } else if (op[i] == OP_IF) {
            lower(arg[i], f->slots);
            emit(" testq %rax, %rax\n je ");
            label(right[i]);
            emit("\n");
        } else if (op[i] == OP_ELSE) {
            emit(" jmp ");
            label(right[i]);
            emit("\n");
            label(arg[i]);
            emit(":\n");
        } else if (op[i] == OP_END) {
            label(arg[i]);
            emit(":\n");
        } else if (op[i] == OP_CONTINUE) {
            emit(" jmp ");
            label(arg[i]);
            emit("\n");
        } else if (op[i] == OP_RETURN) {
            if (type[i] != NONE) lower(arg[i], f->slots);
            emit(" leave\n retq\n");
        } else if (op[i] == GUARD) {
            unsigned skip = u->labels;
            u->labels = skip + 1;
            lower(arg[i], f->slots);
            emit(" testq %rax, %rax\n je ");
            label(skip);
            emit("\n");
            if (right[i]) lower(right[i], f->slots);
            emit(" leave\n retq\n");
            label(skip);
            emit(":\n");
        } else if (op[i] == LOOP) {
            label(right[i]);
            emit(":\n");
            lower(arg[i], f->slots);
            emit(" testq %rax, %rax\n je ");
            label(other[i]);
            emit("\n");
        } else if (op[i] == '}') {
            emit(" jmp ");
            label(arg[i]);
            emit("\n");
            label(right[i]);
            emit(":\n");
        }
    }
}
