
// Sequential named enumerations. Each original name offset fits in
// 16 bits (SPACE is 40960). Store its int value above those bits.
// Return a one-based index so that even the first zero is visible.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
static unsigned enumerator(unsigned at) {
    for (unsigned i = 0; i < constants; ++i) {
        if (same(records[272+i] & 65535, at)) return i + 1;
    }
    return 0;
}

static unsigned enum_literal(unsigned index, unsigned at) {
    unsigned id = node(LITERAL, I32, at);
    if (id) arg[id] = records[272+index-1] >> 16;
    return id;
}
