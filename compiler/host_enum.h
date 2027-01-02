/* Hosted wide source offsets for enumeration constants.
 * Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
 */
static uint64_t enum_names[64];
static uint64_t enum_values[64];

static unsigned enumerator(unsigned at) {
    for (unsigned i = 0; i < constants; ++i) {
        if (same(enum_names[i], at)) return i + 1;
    }
    return 0;
}

static unsigned enum_literal(unsigned index, unsigned at) {
    unsigned id = node(LITERAL, I32, at);
    if (id) arg[id] = enum_values[index-1];
    return id;
}
