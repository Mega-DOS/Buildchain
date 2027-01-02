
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

static void statement(unsigned loop, unsigned resume);

static void enter_scope(unsigned at) {
    if (scope_depth == 16) fail(at, "block nesting limit");
    if (error) return;
    scope_base[scope_depth] = body[0].locals;
    scope_slots[scope_depth] = active_slots;
    scope_depth += 1;
}

static void for_declaration(void) {
    unsigned t = integer();
    unsigned at = declarator();
    unsigned cell = declare_local(t, at, 0);
    need('=');
    store_local(cell, expression(1), at);
    need(';');
    if (!error) ready[cell] = 1;
}

// The iteration expression discards its value. Prefix and postfix
// increments have the same effect here, after the body has executed.
static unsigned for_update(void) {
    bool prefix = take(TOKEN_INCREMENT);
    unsigned at = name();
    unsigned index = local_index(at);
    if (!index) fail(at, "unknown local");
    if (width[index] || cell_type[base_slot[index]] > U64) fail(at, "expected integer local");
    if (!prefix) need(TOKEN_INCREMENT);
    return base_slot[index];
}

static void increment_local(unsigned cell, unsigned at) {
    unsigned one = node(LITERAL, I32, at);
    if (one) arg[one] = 1;
    store_local(cell, add_values(load_local(cell, at), one, at), at);
}

static void loop_statement(unsigned at, bool counted) {
    if (control_depth == 16) fail(at, "control nesting limit");
    if (error) return;
    control_depth += 1;
    need('(');
    if (counted) {
        enter_scope(at);
        for_declaration();
    }
    unsigned test = expression(1);
    unsigned update = 0;
    if (counted) {
        need(';');
        update = for_update();
    }
    need(')');
    if (error) return;
    unsigned opener = node(LOOP, NONE, at);
    if (!opener) return;
    unsigned begin = unit[0].labels;
    unsigned resume = counted ? begin + 2 : begin;
    unit[0].labels = begin + (counted ? 3 : 2);
    arg[opener] = test;
    right[opener] = begin;
    other[opener] = begin + 1;
    statement(opener, resume);
    if (counted) {
        unsigned step = node(OP_END, NONE, at);
        if (step) arg[step] = resume;
        increment_local(update, at);
        leave_scope();
    }
    unsigned end = node('}', NONE, at);
    if (end) {
        arg[end] = begin;
        right[end] = begin + 1;
    }
    for (unsigned i = 1; i <= body[0].slots; ++i) {
        if (ready[i] == opener + 1) ready[i] = 0;
    }
    control_depth = control_depth - 1;
}

// Chained alternatives share one exit. Only entering a branch body
// recursively adds a level to the control-depth charge.
static void conditional(unsigned loop, unsigned resume) {
    struct translation *u = &unit[0];
    unsigned done = 0;
    bool more = true;
    if (control_depth == 16) fail(start, "control nesting limit");
    if (error) return;
    control_depth += 1;
    while (more && !error) {
        unsigned at = start;
        keyword("if");
        need('(');
        unsigned test = expression(1);
        need(')');
        if (accept("return")) {
            unsigned t = value_type(results[body[0].symbol]);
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
            more = accept("else");
        } else {
            unsigned otherwise = u->labels;
            u->labels = u->labels + 1;
            unsigned id = node(OP_IF, NONE, at);
            if (id) {
                arg[id] = test;
                right[id] = otherwise;
            }
            statement(loop, resume);
            more = accept("else");
            if (more) {
                if (!done) {
                    done = u->labels;
                    u->labels = done + 1;
                }
                if (id) other[id] = done;
                id = node(OP_ELSE, NONE, at);
                if (id) {
                    arg[id] = otherwise;
                    right[id] = done;
                }
            } else {
                id = node(OP_END, NONE, at);
                if (id) arg[id] = otherwise;
            }
        }
        if (more && !word("if")) {
            statement(loop, resume);
            more = false;
        }
    }
    if (done) {
        unsigned id = node(OP_END, NONE, start);
        if (id) arg[id] = done;
    }
    control_depth = control_depth - 1;
}

// Statement rows appear after their operands in source order. Structured
// openers and ends carry their own labels, so loops and branches can nest.
static void statement(unsigned loop, unsigned resume) {
    struct function_ir *f = &body[0];
    unsigned at = start;
    if (take('{')) {
        enter_scope(at);
        while (!error && token != '}') { statement(loop, resume); }
        need('}');
        close_static_scope();
        leave_scope();
        return;
    }
    if (accept("static")) {
        block_static();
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
    if (word("if")) {
        conditional(loop, resume);
        return;
    }
    if (word("while") || word("for")) {
        bool counted = word("for");
        next();
        loop_statement(at, counted);
        return;
    }
    if (accept("continue")) {
        if (!loop) fail(at, "continue outside loop");
        unsigned id = node(OP_CONTINUE, NONE, at);
        if (id) arg[id] = resume;
        need(';');
        return;
    }
    if (token == NAME && !local_index(at) && lookup(at)) {
        // Evaluate this call as a statement even if its result is discarded.
        unsigned id = expression(0);
        if (!id) return;
        other[id] = 1;
        need(';');
        return;
    }
    unsigned cell = 0;
    unsigned object = 0;
    bool declaration = word("bool") || word("long") || word("unsigned") ||
                       word("const") || word("struct") || word("char") ||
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
            t = integer();
            if (accept("const")) qualified = true;
            if (take('*')) t += 32 + (qualified ? 64 : 0);
            else if (qualified) fail(start, "expected pointer");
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
        if (!index) object = object_slot(at);
        if (object && (object_value(object, 3) & 2)) fail(at, "const object");
        if (index && !width[index] && cell_type[base_slot[index]] >= 32 && take('[')) {
            unsigned ptr = load_local(base_slot[index], at);
            if (type[ptr] >= 96) fail(at, "const pointer");
            if (type[ptr] > 32 + U64) fail(at, "expected scalar pointer");
            cell = indexed_node(ptr, expression(1), 0, at);
            need(']');
            need('=');
            unsigned value = expression(1);
            need(';');
            store_member(cell, value, at);
            return;
        }
        if ((index || object) && token == TOKEN_ARROW) {
            unsigned pointer = index ? load_local(element(index), at) : load_object(object, at);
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
        statement(0, 0);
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
