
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
        unsigned v = expression(5);
        unsigned id = node('!', I32, at);
        if (id) arg[id] = v;
        return id;
    }
    if (take('-')) {
        unsigned v = expression(5);
        if (type[v] > U64) fail(at, "unsupported pointer negation");
        v = convert(v, promote(type[v]));
        unsigned neg = node(NEGATE, type[v], at);
        if (neg) arg[neg] = v;
        return neg;
    }
    if (word("true") || word("false")) {
        unsigned flag = node(LITERAL, BOOL, at);
        if (flag && word("true")) arg[flag] = 1;
        next();
        return flag;
    }
    at = name();
    unsigned fn = local_index(at);
    if (fn) {
        unsigned value = load_local(element(fn), at);
        if (take('[')) {
            if (type[value] != CHAR + 32 && type[value] != CHAR + 96)
                fail(at, "expected character pointer");
            unsigned index = expression(1);
            if (type[index] > U64) fail(origin[index], "pointer used as index");
            index = convert(index, U64);
            need(']');
            unsigned id = node('[', CHAR, at);
            if (id) {
                arg[id] = value;
                right[id] = index;
            }
            value = id;
        }
        return value;
    }
    fn = enumerator(at);
    if (fn) return enum_literal(fn, at);
    fn = object_slot(at);
    if (fn) {
        if (!records[fn+2]) fail(at, "expected record address");
        return address_node(fn, 0, at);
    }
    fn = lookup(at);
    if (!fn || fn == body[0].symbol) {
        fail(at, "unknown name");
        return 0;
    }
    need('(');
    uint64_t types = params[fn];
    if (unsupported_record(types, false)) fail(at, "unsupported record argument");
    unsigned input = 0;
    while (types && !error) {
        if (token == ')') { fail(start, "too few arguments"); return 0; }
        unsigned value = argument((types & 255) > U64 && (types & 255) < 32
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
    if (kind == '<') return 2;
    if (kind == '+' || kind == '-') return 3;
    if (kind == '*') return 4;
    return 0;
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
    if (!error && token == 128) a = member(a, false);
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
            if (type[a] > U64 || type[b] > U64) fail(at, "unsupported pointer operation");
            unsigned t = common(type[a], type[b]);
            a = convert(a, t);
            b = convert(b, t);
            unsigned id = node(kind, kind == '<' ? I32 : t, at);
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
    if (local && accept("struct")) {
        object_definition();
        return;
    }
    unsigned result_type = function_result(local);
    if (error || result_type == 255) return;
    bool main_function = word("program_main");
    unsigned at = declarator();
    if (!error && object_slot(at)) fail(at, "object name conflict");
    if (!error && enumerator(at)) fail(at, "enumerator conflict");
    unsigned previous = lookup(at);
    need('(');
    uint64_t parameter = parameter_list();
    need(')');
    bool prototype = take(';');
    if (error) return;
    if (previous && (result_type != results[previous] || parameter != params[previous])) {
        fail(at, "incompatible declaration");
        return;
    }
    // Retain entry prototypes too. A later typedef shares this namespace.
    if (main_function && (local || result_type != I64 || parameter)) fail(at, "invalid entry");
    if (prototype) {
        if (local) fail(at, "unsupported static prototype");
        // A compatible redeclaration does not consume another signature.
        if (previous) return;
    }
    if (previous) {
        if (linkage[previous] == DEFINED || linkage[previous] == EXPORTED)
            fail(at, "duplicate function");
        if (local) fail(at, "conflicting linkage");
        // AS cannot turn a previously emitted .extern into a definition.
        if (linkage[previous] == IMPORTED) fail(at, "definition after import unsupported");
    } else if (u->signatures == FUNCTIONS - 1) fail(at, "function limit");
    if (error) return;
    if (!previous) u->signatures = u->signatures + 1;
    unsigned current = previous ? previous : u->signatures;
    f->symbol = current;
    bind_name(current, at);
    results[current] = result_type;
    params[current] = parameter;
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
    f->expression_type = result_type ? type[result] : NONE;
    f->root = result_type ? convert(result, value_type(results[current])) : 0;
}
