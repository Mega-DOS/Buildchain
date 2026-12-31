// compiler/cc.c | Native C23 compiler, first translation unit.
// One file keeps the Stage 0 build independent of host preprocessing.
// See compiler/README.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
typedef unsigned char uint8_t;
typedef unsigned long uint64_t;

enum { SOURCE = 8192, OUTPUT = 32768, NODES = 128, FUNCTIONS = 32, DEPTH = 24 };
enum { END, NAME, NUMBER };
enum { NONE, BOOL, CHAR, I8, U8, I16, U16, I32, U32, I64, U64 };
enum { DEFINED, DECLARED, IMPORTED, EXPORTED };
enum { LITERAL, CONVERT, PARAM, CALL, NEGATE, SELECT };

static uint8_t source[SOURCE];
static uint8_t assembly[OUTPUT];
static uint8_t digits[10];
static unsigned length;
static unsigned used;
static uint8_t diagnostics[4096];
static unsigned logged;
static const char *error;
static unsigned bad;

long have_input(void);
long have_output(void);
long have_log(void);
long read_byte(void);
long write_byte(long byte);
long write_log_byte(long byte);

static void fail(unsigned at, const char *why) {
    if (!error) {
        bad = at;
        error = why;
    }
}

static void put(unsigned c, bool log) {
    if (log) {
        if (logged == 4096) fail(length, "evidence limit");
        else {
            diagnostics[logged] = c;
            logged += 1;
        }
    } else if (!error) {
        if (used == OUTPUT) fail(length, "assembly limit");
        else {
            assembly[used] = c;
            used += 1;
        }
    }
}

static void text(const char *s, bool log) {
    unsigned i = 0;
    while (s[i]) {
        put(s[i], log);
        i += 1;
    }
}
static void emit(const char *s) { text(s, false); }
static void report(const char *s) { text(s, true); }

static void decimal(unsigned value, bool log) {
    unsigned n = 0;
    while (value || !n) {
        unsigned q = value / 10;
        digits[n] = '0' + value - q * 10;
        value = q;
        n += 1;
    }
    while (n) {
        n = n - 1;
        put(digits[n], log);
    }
}

// Byte offsets refer to the unmodified input, including CR and LF.
static unsigned pos;
static unsigned start;
static unsigned token;
static unsigned number;
static unsigned number_type;

static unsigned peek(void) { return pos < length ? source[pos] : 0; }

static void trivia(void) {
    bool more = true;
    while (more && !error) {
        while (peek() == ' ' || (peek() >= 9 && peek() <= 13)) { pos += 1; }
        more = false;
        if (peek() == '/' && pos + 1 < length) {
            unsigned c = source[pos+1];
            if (c == '/') {
                pos += 2;
                while (pos < length && peek() != 10 && peek() != 13) { pos += 1; }
                more = true;
            } else if (c == '*') {
                unsigned begin = pos;
                pos += 2;
                while (pos + 1 < length && !(peek() == '*' && source[pos+1] == '/')) {
                    pos += 1;
                }
                if (pos + 1 >= length) fail(begin, "unterminated comment");
                else pos += 2;
                more = true;
            }
        }
    }
}

static bool letter(unsigned c) {
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_';
}
static bool digit(unsigned c) { return c >= '0' && c <= '9'; }


static void next(void) {
    token = END;
    if (error) return;
    trivia();
    if (error) return;
    start = pos;
    if (pos == length) return;
    unsigned c = peek();
    if (letter(c)) {
        token = NAME;
        while (letter(peek()) || digit(peek())) { pos += 1; }
        if (pos - start > 31) fail(start, "identifier limit");
    } else if (digit(c)) {
        token = NUMBER;
        number = 0;
        if (c == '0' && pos + 1 < length && digit(source[pos+1])) {
            fail(start, "octal literal unsupported");
        }
        while (digit(peek()) && !error) {
            unsigned d = peek() - '0';
            if (number > (4294967295u - d) / 10) fail(start, "literal overflow");
            else number = number * 10 + d;
            pos += 1;
        }
        number_type = number > 2147483647 ? I64 : I32;
        if (peek() == 'u' || peek() == 'U') {
            pos += 1;
            number_type = U32;
        }
        if (letter(peek()) || digit(peek())) fail(start, "invalid integer suffix");
    } else if (c >= 33 && c <= 126) {
        token = c;
        pos += 1;
        if ((c == '-' || c == '+') && c == peek()) fail(start, "unsupported operator");
    } else fail(start, "invalid byte");
}

static bool word(const char *s) {
    if (token != NAME) return false;
    unsigned i = 0;
    while (s[i] && i < pos - start && source[start+i] == s[i]) { i += 1; }
    return !s[i] && i == pos - start;
}
static void need(unsigned kind) {
    if (token != kind) fail(start, "unexpected token");
    else next();
}
static void keyword(const char *s) {
    if (!word(s)) fail(start, "expected keyword");
    else next();
}

static bool take(unsigned kind) {
    if (token != kind) return false;
    next();
    return true;
}
static bool accept(const char *s) {
    if (!word(s)) return false;
    next();
    return true;
}

// A name is a span in the original input. Only function signatures survive
// the closing brace. A definition can reuse a prototype's earlier slot,
// so keep the signature count separate from the function being parsed.
static uint64_t names[FUNCTIONS];
static uint64_t results[FUNCTIONS];
static uint64_t params[FUNCTIONS];
static uint64_t linkage[FUNCTIONS];
static unsigned signatures;
static unsigned current;
static unsigned formal;
static unsigned exports;
static unsigned expression_type;

static bool reserved(void) {
    static const uint8_t words[] =
        "alignas alignof auto bool break case char const constexpr continue default do double "
        "else enum extern false float for goto if inline int long nullptr register restrict "
        "return short signed sizeof static static_assert struct switch thread_local true typedef "
        "typeof typeof_unqual union unsigned void volatile while _Alignas _Alignof _Atomic "
        "_BitInt _Bool _Complex _Decimal32 _Decimal64 _Decimal128 _Generic _Imaginary "
        "_Noreturn _Static_assert _Thread_local ";
    unsigned begin = 0;
    while (begin < sizeof words - 1) {
        unsigned end = begin;
        while (words[end] != ' ') { end += 1; }
        unsigned n = end - begin;
        if (n == pos - start) {
            unsigned i = 0;
            while (i < n && source[start+i] == words[begin+i]) { i += 1; }
            if (i == n) return true;
        }
        begin = end + 1;
    }
    return false;
}
static unsigned name(void) {
    unsigned at = start;
    if (token != NAME || reserved()) fail(at, "expected identifier");
    else next();
    return at;
}
static unsigned span(unsigned at) {
    unsigned i = at;
    while (i < length && (letter(source[i]) || digit(source[i]))) { i += 1; }
    return i - at;
}
static bool same(unsigned a, unsigned b) {
    unsigned n = span(a);
    if (n != span(b)) return false;
    for (unsigned i = 0; i < n; ++i) {
        if (source[a+i] != source[b+i]) return false;
    }
    return true;
}
static unsigned lookup(unsigned at) {
    for (unsigned i = 1; i <= signatures; ++i) {
        if (same(names[i], at)) return i;
    }
    return 0;
}

// LP64. All types below int fit in int. For the supported ranks above
// promotion, a wider signed type represents every value of a narrower
// unsigned type. At a tie the unsigned type wins.
static unsigned promote(unsigned t) { return t < I32 ? I32 : t; }
static unsigned common(unsigned a, unsigned b) {
    a = promote(a);
    b = promote(b);
    return a > b ? a : b;
}

static unsigned integer(void) {
    if (accept("bool")) return BOOL;
    bool u = accept("unsigned");
    bool sign = !u && accept("signed");
    // Plain char has signed representation here but distinct C type.
    if (accept("char")) return u ? U8 : sign ? I8 : CHAR;
    unsigned t = I32;
    if (accept("short")) t = I16;
    else if (accept("long")) t = I64;
    if (!accept("int") && !u && !sign && t == I32) fail(start, "expected type");
    return u ? t + 1 : t;
}

// Bounded per-function IR. Node zero propagates a failed parse. A node
// owns up to three operands. CALL stores its callee index in right[]
// and its physical source offset in other[].
static uint64_t op[NODES];
static uint64_t type[NODES];
static uint64_t arg[NODES];
static uint64_t right[NODES];
static uint64_t other[NODES];
static unsigned count;
static unsigned peak;
static unsigned depth;
static unsigned labels;

static unsigned node(unsigned kind, unsigned result, unsigned value) {
    if (count == NODES - 1) fail(start, "IR limit");
    if (error) return 0;
    count += 1;
    op[count] = kind;
    type[count] = result;
    arg[count] = value;
    right[count] = 0;
    other[count] = 0;
    return count;
}
static unsigned convert(unsigned id, unsigned target) {
    if (type[id] == target) return id;
    return node(CONVERT, target, id);
}
static unsigned binary(unsigned kind, unsigned a, unsigned b) {
    unsigned t = common(type[a], type[b]);
    unsigned left = convert(a, t);
    unsigned rhs = convert(b, t);
    unsigned id = node(kind, t, left);
    right[id] = rhs;
    return id;
}
static unsigned conditional(unsigned test, unsigned yes, unsigned no) {
    unsigned t = common(type[yes], type[no]);
    unsigned a = convert(yes, t);
    unsigned b = convert(no, t);
    unsigned id = node(SELECT, t, test);
    right[id] = a;
    other[id] = b;
    return id;
}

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

// AMD64. Every expression leaves its type's canonical value in RAX.
// Each live left operand gets a fixed slot, so RSP stays aligned at calls.
static void symbol(unsigned index, bool log) {
    unsigned at = names[index];
    unsigned n = span(at);
    for (unsigned i = 0; i < n; ++i) put(source[at+i], log);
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

static void lower(unsigned id, unsigned live) {
    if (error) return;
    if (depth == DEPTH) {
        fail(names[current], "expression depth");
        return;
    }
    depth += 1;
    unsigned kind = op[id];
    unsigned a = arg[id];
    unsigned b = right[id];
    unsigned t = type[id];
    if (kind == LITERAL) immediate(a);
    else if (kind == PARAM) emit(" movq -8(%rbp), %rax\n");
    else if (kind == CALL) {
        if (a) {
            lower(a, live);
            emit(" movq %rax, %rdi\n");
        }
        emit(" call ");
        symbol(b, false);
        emit("\n");
        // Only AL is defined for a bool result. Ignore any high bits.
        if (t == BOOL) emit(" movzbq %al, %rax\n");
        else canonical(t);
    } else if (kind == SELECT) {
        unsigned first = labels;
        labels += 2;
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
        else fail(names[current], "unknown IR node");
        canonical(t);
    }
    depth = depth - 1;
}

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

static void record_call(unsigned id) {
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
    decimal(other[id], true);
    report(" argument=");
    if (params[fn]) describe(params[fn]);
    else report("none");
    report(" result=");
    describe(results[fn]);
    report("\r\n");
}

static void generate(unsigned root) {
    // A helper's object carries its own export and no invented entry.
    if (linkage[current] == EXPORTED) {
        emit(".globl ");
        symbol(current, false);
        emit("\n");
    }
    // Every binary node can hold at most one pending word. Reserve that
    // conservative bound for the function, plus one slot for its parameter.
    unsigned slots = params[current] ? 1 : 0;
    for (unsigned i = 1; i <= count; ++i) {
        if (op[i] == '+' || op[i] == '-' || op[i] == '*') slots += 1;
        if (op[i] == CALL) record_call(i);
    }
    unsigned frame = (slots + 1) / 2 * 16;
    report("function ");
    symbol(current, true);
    report(" expression=");
    describe(expression_type);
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
    lower(root, params[current] ? 1 : 0);
    emit(" leave\n retq\n");
}

// The zero-argument stream accepts one exact first-line request. Never
// splice or renumber the source. AS owns the ordinary program record.
static void object_role(void) {
    const char *request = "#pragma megados role program";
    unsigned i = 0;
    while (request[i] && i < length && source[i] == request[i]) { i += 1; }
    if (i < 7) return;  // No leading #pragma. Keep the legacy stream.
    if (request[i] || i == length || (source[i] != 10 && source[i] != 13)) {
        fail(i, "expected #pragma megados role program");
        return;
    }
    pos = i;
    emit(".role program\n");
}

static void translate(void) {
    object_role();
    next();
    emit(".text\n");
    while (!error && token != END) {
        unsigned root = function();
        if (!error && root) generate(root);
        if (count > peak) peak = count;
        count = 0;
    }
    if (!exports) fail(length, "missing entry");
    if (!error) {
        report("source=");
        decimal(length, true);
        report(" assembly=");
        decimal(used, true);
        report(" peak_nodes=");
        decimal(peak, true);
        report("\r\ncompiled\r\n");
    }
}

long stream_main(void) {
    if (!have_input() || !have_output() || !have_log()) return 2;
    long c = read_byte();
    while (c >= 0 && !error) {
        if (!c || c > 126 || (c < 32 && (c < 9 || c > 13))) fail(length, "invalid byte");
        else if (length == SOURCE) fail(length, "source limit");
        else {
            source[length] = c;
            length += 1;
            c = read_byte();
        }
    }
    if (c < -1) fail(length, "read failed");
    if (!error) translate();
    unsigned i = 0;
    while (!error && i < used) {
        if (write_byte(assembly[i])) fail(length, "output full");
        i += 1;
    }
    // A failed translation must not mix partial success records with
    // the single first diagnostic. Both streams are private until exit.
    if (error) {
        logged = 0;
        report("byte ");
        decimal(bad, true);
        report(" - ");
        report(error);
        report("\r\n");
    }
    for (unsigned j = 0; j < logged; ++j) {
        if (write_log_byte(diagnostics[j])) return 2;
    }
    return error ? 1 : 0;
}
