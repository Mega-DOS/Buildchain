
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
