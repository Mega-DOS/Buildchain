
static unsigned atom(void) {
    unsigned at = start;
    if (token == 34) {
        struct translation *u = &unit[0];
        unsigned id = node(34, CHAR + 96, at);
        if (id) {
            arg[id] = u->labels;
            u->labels = u->labels + 1;
        }
        next();
        return id;
    }
    if (token == NUMBER) {
        unsigned literal = node(LITERAL, number_type, at);
        if (literal) arg[literal] = number;
        next();
        return literal;
    }
    if (take('(')) {
        unsigned inner = expression(1);
        need(')');
        return inner;
    }
    if (take('!')) {
        unsigned v = expression(10);
        unsigned id = node('!', I32, at);
        if (id) arg[id] = v;
        return id;
    }
    if (take('-')) {
        unsigned v = expression(10);
        if (type[v] > U64) fail(at, "unsupported pointer negation");
        v = convert(v, promote(type[v]));
        unsigned neg = node(NEGATE, type[v], at);
        if (neg) arg[neg] = v;
        return neg;
    }
    // A zero literal with no pointee can convert to any pointer, but
    // unlike integer zero it cannot silently become an integer value.
    if (accept("nullptr")) return node(LITERAL, NONE + 32, at);
    if (word("true") || word("false")) {
        unsigned flag = node(LITERAL, BOOL, at);
        if (flag && word("true")) arg[flag] = 1;
        next();
        return flag;
    }
    at = name();
    unsigned fn = local_index(at);
    unsigned value = 0;
    unsigned extent = 0;
    if (fn) {
        value = load_local(element(fn), at);
    } else {
        fn = object_slot(at);
        if (fn) {
            extent = object_value(fn, 2);
            if (extent) value = address_node(fn, 0, at);
            else if (object_value(fn, 1) > U64 && object_value(fn, 1) < 32)
                fail(at, "expected record address");
            else value = load_object(fn, at);
        }
    }
    if (value) {
        if (take('[')) {
            unsigned index = expression(1);
            need(']');
            value = indexed_node(value, index, extent, at);
            fn = type[value];
            fn = fn >= 96 ? fn - 96 : fn >= 32 ? fn - 32 : NONE;
            if (fn <= U64) value = load_address(value, at);
        }
        return value;
    }
    fn = enumerator(at);
    if (fn) return enum_literal(fn, at);
    fn = lookup(at);
    if (!fn) {
        fail(at, "unknown name");
        return 0;
    }
    need('(');
    uint64_t types = params[fn];
    if (unsupported_record(types, false)) fail(at, "unsupported record argument");
    unsigned input = 0;
    while (types && !error) {
        if (token == ')') { fail(start, "too few arguments"); return 0; }
        value = argument((types & 255) > U64 && (types & 255) < 32
                         ? pair_literal(types & 255) : expression(1), types, input);
        input = append_argument(input, value);
        types = types >> 8;
        if (types) {
            if (token == ')') fail(start, "too few arguments");
            need(',');
        }
    }
    if (token == ',' || (!params[fn] && token != ')')) fail(start, "too many arguments");
    need(')');
    return call(at, fn, input);
}

static unsigned priority(unsigned kind) {
    if (kind == '?') return 1;
    if (kind == TOKEN_LOGICAL_OR) return 2;
    if (kind == TOKEN_LOGICAL_AND) return 3;
    if (kind == '&') return 4;
    if (kind == TOKEN_EQUAL || kind == TOKEN_NOT_EQUAL) return 5;
    if (kind == '<' || kind == '>' || kind == TOKEN_LESS_EQUAL ||
        kind == TOKEN_GREATER_EQUAL) return 6;
    if (kind == TOKEN_SHIFT_LEFT || kind == TOKEN_SHIFT_RIGHT) return 7;
    if (kind == '+' || kind == '-') return 8;
    if (kind == '*' || kind == '/' || kind == '%') return 9;
    return 0;
}

static bool logical_token(unsigned kind) {
    return kind == TOKEN_LOGICAL_AND || kind == TOKEN_LOGICAL_OR;
}

static bool comparison_operation(unsigned kind) {
    return (kind >= OP_LESS && kind <= OP_EQUAL) || kind == OP_NOT_EQUAL;
}

static bool logical_operation(unsigned kind) {
    return kind == OP_LOGICAL_AND || kind == OP_LOGICAL_OR;
}

static unsigned operation(unsigned kind) {
    if (kind == '<') return OP_LESS;
    if (kind == TOKEN_LESS_EQUAL) return OP_LESS_EQUAL;
    if (kind == '>') return OP_GREATER;
    if (kind == TOKEN_GREATER_EQUAL) return OP_GREATER_EQUAL;
    if (kind == TOKEN_EQUAL) return OP_EQUAL;
    if (kind == TOKEN_NOT_EQUAL) return OP_NOT_EQUAL;
    if (kind == TOKEN_LOGICAL_AND) return OP_LOGICAL_AND;
    if (kind == TOKEN_LOGICAL_OR) return OP_LOGICAL_OR;
    if (kind == TOKEN_SHIFT_LEFT) return OP_SHIFT_LEFT;
    if (kind == TOKEN_SHIFT_RIGHT) return OP_SHIFT_RIGHT;
    if (kind == '&') return OP_BIT_AND;
    return kind;
}

static unsigned expression(unsigned min) {
    if (depth == DEPTH) fail(start, "nesting limit");
    if (error) return 0;
    depth += 1;
    // Keep nonrecursive layout queries alongside atom, so neither
    // needs the other's frame at maximum expression depth.
    unsigned a = word("sizeof") || word("alignof") || word("__builtin_offsetof")
                 ? layout_query() : token == '&' ? address_of() : atom();
    if (!min) {
        depth = depth - 1;
        return a;
    }
    if (type[a] == NONE) fail(origin[a], "unsupported void call");
    if (!error && (token == TOKEN_ARROW || token == '.')) a = member(a, false);
    while (!error && priority(token) >= min) {
        unsigned kind = token;
        unsigned at = start;
        next();
        if (kind == '?') {
            unsigned yes = expression(1);
            need(':');
            unsigned no = expression(1);
            unsigned choice = alternatives(at, yes, no);
            if (choice) arg[choice] = a;
            a = choice;
        } else {
            unsigned b = expression(priority(kind) + 1);
            unsigned t = I32;
            if (!logical_token(kind)) {
                if (type[a] > U64 || type[b] > U64) fail(at, "unsupported pointer operation");
                if (kind == TOKEN_SHIFT_LEFT || kind == TOKEN_SHIFT_RIGHT) {
                    a = convert(a, promote(type[a]));
                    b = convert(b, promote(type[b]));
                    t = type[a];
                    if (kind == TOKEN_SHIFT_RIGHT && t != U32 && t != U64)
                        fail(at, "unsigned right shift required");
                } else {
                    t = common(type[a], type[b]);
                    a = convert(a, t);
                    b = convert(b, t);
                }
                if ((kind == '/' || kind == '%') && t != U32)
                    fail(at, "unsigned int division required");
                if (comparison_operation(operation(kind))) t = I32;
            }
            unsigned id = node(operation(kind), t, at);
            if (id) {
                arg[id] = a;
                right[id] = b;
            }
            a = id;
        }
    }
    depth = depth - 1;
    return a;
}

static void function(void) {
    struct translation *u = &unit[0];
    struct function_ir *f = &body[0];
    bool local = accept("static");
    unsigned result_type = NONE;
    if (local && accept("void")) result_type = NONE;
    else if (local) result_type = parameter_type();
    else result_type = function_result(local);
    if (error || result_type == 255) return;
    bool main_function = word("program_main");
    unsigned at = declarator();
    if (local && token != '(') {
        object_definition(result_type, at);
        return;
    }
    if (!error && object_slot(at)) fail(at, "object name conflict");
    if (!error && enumerator(at)) fail(at, "enumerator conflict");
    unsigned previous = lookup(at);
    need('(');
    uint64_t parameter = parameter_list();
    active_slots = f->slots;
    need(')');
    bool prototype = take(';');
    if (error) return;
    if (previous && (result_type != results[previous] || parameter != params[previous])) {
        fail(at, "incompatible declaration");
        return;
    }
    if (previous && internal_linkage[previous] != local) {
        fail(at, "conflicting linkage");
        return;
    }
    // Retain entry prototypes too. A later typedef shares this namespace.
    if (main_function && (local || result_type != I64 || parameter)) fail(at, "invalid entry");
    if (prototype) {
        // A compatible redeclaration does not consume another signature.
        if (previous) return;
    }
    if (previous) {
        if (linkage[previous] == DEFINED || linkage[previous] == EXPORTED)
            fail(at, "duplicate function");
        // Only external calls emit imports before the end of translation.
        if (linkage[previous] == IMPORTED) fail(at, "definition after import unsupported");
    } else if (u->signatures == FUNCTIONS - 1) fail(at, "function limit");
    if (error) return;
    if (!previous) u->signatures = u->signatures + 1;
    unsigned current = previous ? previous : u->signatures;
    f->symbol = current;
    bind_name(current, at);
    results[current] = result_type;
    params[current] = parameter;
    internal_linkage[current] = local;
    if (prototype) {
        linkage[current] = DECLARED;
        return;
    }
    linkage[current] = local ? DEFINED : EXPORTED;
    if (!local) u->exports = u->exports + 1;
    definition_parameters(at, parameter);
    if (error) return;
    need('{');
    unsigned result = statements();
    close_static_scope();
    f->expression_type = result_type ? type[result] : NONE;
    f->root = result_type ? convert(result, value_type(results[current])) : 0;
}
