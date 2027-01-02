
static unsigned expression(unsigned min);

static unsigned add_local(unsigned cell, unsigned value, unsigned at) {
    unsigned previous = load_local(cell, at);
    if (type[previous] > U64 || type[value] > U64)
        fail(at, "unsupported pointer operation");
    unsigned t = common(type[previous], type[value]);
    previous = convert(previous, t);
    value = convert(value, t);
    unsigned sum = node('+', t, at);
    if (sum) {
        arg[sum] = previous;
        right[sum] = value;
    }
    return sum;
}

// Statement rows appear after their operands in source order. A guard
// owns its early return. Loops have a matching end row and cannot nest.
static unsigned statements(void) {
    struct function_ir *f = &body[0];
    unsigned loop = 0;
    while (!error && !word("return") &&
           !(results[f->symbol] == NONE && !loop && token == '}')) {
        unsigned at = start;
        if (accept("if")) {
            need('(');
            unsigned test = expression(1);
            need(')');
            keyword("return");
            unsigned t = value_type(results[f->symbol]);
            unsigned value = 0;
            if (t == NONE) {
                if (token != ';') fail(start, "void return value");
            } else value = convert(expression(1), t);
            need(';');
            unsigned id = node(GUARD, t, at);
            if (id) {
                arg[id] = test;
                right[id] = value;
            }
        } else if (accept("while")) {
            if (loop) fail(at, "nested loop unsupported");
            need('(');
            unsigned test = expression(1);
            need(')');
            need('{');
            loop = node(LOOP, NONE, at);
            if (loop) arg[loop] = test;
        } else if (loop && take('}')) {
            unsigned end = node('}', NONE, at);
            if (end) arg[end] = loop;
            for (unsigned i = 1; i <= f->slots; ++i) {
                if (ready[i] == 2) ready[i] = 0;
            }
            loop = 0;
        } else if (token == NAME && !local_index(at) && lookup(at) && !results[lookup(at)]) {
            // Precedence zero parses a standalone call, never a value.
            if (!expression(0)) return 0;
            need(';');
        } else {
            unsigned cell = 0;
            if (!loop && (word("long") || word("unsigned") || (token == NAME && alias_type(at)))) {
                unsigned t = integer();
                at = declarator();
                if (take('[')) {
                    if (t != U8 || token != NUMBER || !number) fail(start, "expected byte array extent");
                    cell = declare_local(t, at, number);
                    need(NUMBER);
                    need(']');
                    need(';');
                    continue;
                }
                cell = declare_local(t, at, 0);
            } else {
                at = name();
                unsigned index = local_index(at);
                if (index && index <= f->parameters && token == TOKEN_ARROW) {
                    cell = member(load_local(index, at), true);
                    need('=');
                    unsigned value = expression(1);
                    need(';');
                    store_member(cell, value, at);
                    continue;
                }
                if (index <= f->parameters) fail(at, "unknown local");
                if (error) return 0;
                cell = element(index);
            }
            unsigned value = 0;
            if (take('+' + 128)) value = add_local(cell, expression(1), at);
            else {
                need('=');
                value = expression(1);
            }
            need(';');
            store_local(cell, value, at);
            if (!error && !ready[cell]) ready[cell] = loop ? 2 : 1;
        }
    }
    if (loop) fail(start, "expected loop end");
    if (results[f->symbol] == NONE) {
        if (take('}')) return 0;
        keyword("return");
        if (token != ';') fail(start, "void return value");
        need(';');
        need('}');
        return 0;
    }
    keyword("return");
    unsigned result = expression(1);
    need(';');
    need('}');
    return result;
}
