
// LP64. All types below int fit in int. For the supported ranks above
// promotion, a wider signed type represents every value of a narrower
// unsigned type. At a tie the unsigned type wins.
static unsigned promote(unsigned t) { return t < I32 ? I32 : t; }
static unsigned common(unsigned a, unsigned b) {
    a = promote(a);
    b = promote(b);
    return a > b ? a : b;
}

// Sixteen file-scope integer typedefs. Each pair retains an original
// spelling offset and its canonical LP64 type. No local shadowing yet.
static uint64_t type_names[32];
static unsigned aliases;

static unsigned alias_type(unsigned at) {
    for (unsigned i = 0; i < aliases; ++i) {
        if (same(type_names[i*2], at)) return type_names[i*2+1];
    }
    return NONE;
}

static unsigned declarator(void) {
    unsigned at = name();
    if (!error && alias_type(at)) fail(at, "typedef name conflict");
    return at;
}

static unsigned integer(void) {
    unsigned named_type = token == NAME ? alias_type(start) : NONE;
    if (named_type) {
        next();
        return named_type;
    }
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

static unsigned enumerator(unsigned at);
static unsigned object_slot(unsigned at);

static void type_alias(void) {
    unsigned t = integer();
    unsigned at = name();
    if (error) return;
    unsigned old = alias_type(at);
    if (lookup(at) || enumerator(at) || object_slot(at) || (old && old != t))
        fail(at, "typedef name conflict");
    if (!old && aliases == 16) fail(at, "typedef limit");
    need(';');
    if (!error && !old) {
        type_names[aliases*2] = at;
        type_names[aliases*2+1] = t;
        aliases += 1;
    }
}
