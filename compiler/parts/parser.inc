
static unsigned atom(void) {
    unsigned at = start;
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
    if (take('-')) {
        unsigned v = expression(5);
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
    unsigned current = body[0].symbol;
    if (params[current] && same(at, body[0].formal)) return node(PARAM, params[current], at);
    unsigned fn = local_index(at);
    if (fn) return load_local(element(fn), at);
    fn = lookup(at);
    if (!fn || fn == current) {
        fail(at, "unknown name");
        return 0;
    }
    need('(');
    unsigned input = 0;
    if (params[fn]) {
        if (token == ')') fail(start, "too few arguments");
        else input = convert(expression(1), params[fn]);
        if (token == ',') fail(start, "too many arguments");
    } else if (token != ')') fail(start, "too many arguments");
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
                 ? layout_query() : atom();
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
    if (!local && word("extern")) next();
    unsigned result_type = integer();
    bool main_function = word("program_main");
    unsigned at = declarator();
    unsigned previous = lookup(at);
    need('(');
    unsigned parameter = NONE;
    bool named = false;
    if (!accept("void")) {
        parameter = integer();
        if (token != ')') {
            f->formal = declarator();
            named = true;
        }
    }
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
    if (parameter && !named) fail(at, "missing parameter name");
    need('{');
    unsigned result = statements();
    f->expression_type = type[result];
    f->root = convert(result, results[current]);
}
