
static unsigned expression(unsigned min);

static unsigned add_values(unsigned previous, unsigned value, unsigned at) {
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

static void statement(unsigned loop);

// Statement rows appear after their operands in source order. Structured
// openers and ends carry their own labels, so loops and branches can nest.
static void statement(unsigned loop) {
    struct function_ir *f = &body[0];
    struct translation *u = &unit[0];
    unsigned at = start;
    if (take('{')) {
        if (scope_depth == 16) fail(at, "block nesting limit");
        if (!error) {
            scope_base[scope_depth] = f->locals;
            scope_slots[scope_depth] = active_slots;
            scope_depth += 1;
        }
        while (!error && token != '}') { statement(loop); }
        need('}');
        leave_scope();
        return;
    }
    if (accept("return")) {
        unsigned t = value_type(results[f->symbol]);
        unsigned value = 0;
        if (t == NONE) {
            if (token != ';') fail(start, "void return value");
        } else value = convert(expression(1), t);
        need(';');
        unsigned id = node(OP_RETURN, t, at);
        if (id) arg[id] = value;
        return;
    }
    if (accept("if")) {
        need('(');
        unsigned test = expression(1);
        need(')');
        if (word("return")) {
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
        } else {
            if (control_depth == 16) fail(at, "control nesting limit");
            if (!error) control_depth += 1;
            unsigned otherwise = u->labels;
            u->labels = u->labels + 1;
            unsigned done = u->labels;
            u->labels = u->labels + 1;
            unsigned id = node(OP_IF, NONE, at);
            if (id) {
                arg[id] = test;
                right[id] = otherwise;
                other[id] = done;
            }
            statement(loop);
            if (accept("else")) {
                id = node(OP_ELSE, NONE, at);
                if (id) {
                    arg[id] = otherwise;
                    right[id] = done;
                }
                statement(loop);
                id = node(OP_END, NONE, at);
                if (id) arg[id] = done;
            } else {
                id = node(OP_END, NONE, at);
                if (id) arg[id] = otherwise;
            }
            if (control_depth) control_depth = control_depth - 1;
        }
        return;
    }
    if (accept("while")) {
        if (control_depth == 16) fail(at, "control nesting limit");
        if (!error) control_depth += 1;
        unsigned begin = u->labels;
        u->labels = u->labels + 1;
        unsigned done = u->labels;
        u->labels = u->labels + 1;
        need('(');
        unsigned test = expression(1);
        need(')');
        unsigned id = node(LOOP, NONE, at);
        if (id) {
            arg[id] = test;
            right[id] = begin;
            other[id] = done;
        }
        unsigned opener = id;
        statement(opener);
        unsigned end = node('}', NONE, at);
        if (end) {
            arg[end] = begin;
            right[end] = done;
        }
        for (unsigned i = 1; i <= f->slots; ++i) {
            if (ready[i] == opener + 1) ready[i] = 0;
        }
        if (control_depth) control_depth = control_depth - 1;
        return;
    }
    if (accept("continue")) {
        if (!loop) fail(at, "continue outside loop");
        unsigned id = node(OP_CONTINUE, NONE, at);
        if (id) arg[id] = right[loop];
        need(';');
        return;
    }
    if (token == NAME && !local_index(at) && lookup(at) && !results[lookup(at)]) {
        // Precedence zero parses a standalone call, never a value.
        if (!expression(0)) return;
        need(';');
        return;
    }
    unsigned cell = 0;
    unsigned object = 0;
    bool declaration = word("bool") || word("long") || word("unsigned") ||
                       word("const") || word("struct") ||
                       (token == NAME && alias_type(at));
    if (declaration) {
        bool qualified = accept("const");
        unsigned t = NONE;
        if (accept("struct")) {
            t = U64 + 1 + tag_index(name(), false);
            if (accept("const")) qualified = true;
            if (!take('*')) fail(start, "expected record pointer");
            t += 32 + (qualified ? 64 : 0);
        } else {
            if (qualified) fail(start, "expected struct");
            t = integer();
        }
        at = declarator();
        if (take('[')) {
            if (t != U8 || token != NUMBER || !number) fail(start, "expected byte array extent");
            cell = declare_local(t, at, number);
            need(NUMBER);
            need(']');
            need(';');
            return;
        }
        cell = declare_local(t, at, 0);
    } else {
        at = name();
        unsigned index = local_index(at);
        object = object_slot(at);
        if ((index || object) && token == TOKEN_ARROW) {
            unsigned pointer = index ? load_local(index, at) : load_object(object, at);
            cell = member(pointer, true);
            need('=');
            unsigned value = expression(1);
            need(';');
            store_member(cell, value, at);
            return;
        }
        if (object && object_value(object, 2)) {
            need('[');
            unsigned subscript = expression(1);
            need(']');
            if (object_value(object, 1) > U64 && object_value(object, 1) < 32) {
                unsigned pointer = address_node(object, 0, at);
                pointer = indexed_node(pointer, subscript, object_value(object, 2), at);
                if (token != '.') fail(start, "expected member");
                cell = member(pointer, true);
                need('=');
                unsigned value = expression(1);
                need(';');
                store_member(cell, value, at);
                return;
            }
            need('=');
            unsigned value = expression(1);
            need(';');
            store_object_element(object, subscript, value);
            return;
        }
        if (!index && !object) fail(at, "unknown local");
        if (error) return;
        if (index) cell = element(index);
    }
    unsigned value = 0;
    bool add = take('+' + 128);
    if (!add) need('=');
    if (add) {
        unsigned previous = object ? load_object(object, at) : load_local(cell, at);
        value = add_values(previous, expression(1), at);
    } else value = expression(1);
    need(';');
    if (object) store_object(object, value, at);
    else {
        store_local(cell, value, at);
        if (!error && !ready[cell]) ready[cell] = loop ? loop + 1 : 1;
    }
}

static unsigned statements(void) {
    struct function_ir *f = &body[0];
    while (!error && !word("return") &&
           !(results[f->symbol] == NONE && token == '}')) {
        statement(0);
    }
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
