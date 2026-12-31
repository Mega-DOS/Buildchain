
static unsigned expression(unsigned min);
static unsigned atom(void) {
    if (token == NUMBER) {
        unsigned literal = node(LITERAL, number_type, number);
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
        unsigned t = promote(type[v]);
        return node(NEGATE, t, convert(v, t));
    }
    if (accept("true")) return node(LITERAL, BOOL, 1);
    if (accept("false")) return node(LITERAL, BOOL, 0);
    unsigned at = name();
    if (params[current] && same(at, formal)) return node(PARAM, params[current], 0);
    unsigned fn = lookup(at);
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
    unsigned id = node(CALL, results[fn], input);
    right[id] = fn;
    other[id] = at;
    return id;
}

static unsigned priority(unsigned kind) {
    if (kind == '?') return 1;
    if (kind == '+' || kind == '-') return 2;
    if (kind == '*') return 3;
    return 0;
}

static unsigned expression(unsigned min) {
    if (depth == DEPTH) fail(start, "nesting limit");
    if (error) return 0;
    depth += 1;
    unsigned a = atom();
    while (!error && priority(token) >= min) {
        unsigned kind = token;
        next();
        if (kind == '?') {
            unsigned yes = expression(1);
            need(':');
            unsigned no = expression(1);
            a = conditional(a, yes, no);
        } else {
            unsigned b = expression(priority(kind) + 1);
            a = binary(kind, a, b);
        }
    }
    depth = depth - 1;
    return a;
}

static unsigned function(void) {
    bool local = accept("static");
    if (!local && word("extern")) next();
    unsigned result_type = integer();
    bool main_function = word("program_main");
    unsigned at = name();
    unsigned previous = lookup(at);
    need('(');
    unsigned parameter = NONE;
    bool named = false;
    if (!accept("void")) {
        parameter = integer();
        if (token != ')') {
            formal = name();
            named = true;
        }
    }
    need(')');
    bool prototype = take(';');
    if (error) return 0;
    if (previous && (result_type != results[previous] || parameter != params[previous])) {
        fail(at, "incompatible declaration");
        return 0;
    }
    if (main_function) {
        if (local || result_type != I64 || parameter) fail(at, "invalid entry");
        if (prototype) return 0;
    } else if (prototype) {
        if (local) fail(at, "unsupported static prototype");
        // A compatible redeclaration does not consume another signature.
        if (previous) return 0;
    }
    if (previous) {
        if (linkage[previous] == DEFINED || linkage[previous] == EXPORTED)
            fail(at, "duplicate function");
        if (local) fail(at, "conflicting linkage");
        // AS cannot turn a previously emitted .extern into a definition.
        if (linkage[previous] == IMPORTED) fail(at, "definition after import unsupported");
    } else if (signatures == FUNCTIONS - 1) fail(at, "function limit");
    if (error) return 0;
    if (!previous) signatures += 1;
    current = previous ? previous : signatures;
    names[current] = at;
    results[current] = result_type;
    params[current] = parameter;
    if (prototype) {
        linkage[current] = DECLARED;
        return 0;
    }
    linkage[current] = local ? DEFINED : EXPORTED;
    if (!local) exports += 1;
    if (parameter && !named) fail(at, "missing parameter name");
    need('{');
    keyword("return");
    unsigned result = expression(1);
    need(';');
    need('}');
    expression_type = type[result];
    return convert(result, results[current]);
}
