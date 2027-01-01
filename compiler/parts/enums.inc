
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

static void enum_definition(unsigned tag) {
    if (find_tag(tag) != 16) fail(tag, "duplicate tag");
    if (tags == 16) fail(tag, "tag limit");
    if (error) return;
    unsigned row = tags * 5;
    records[row] = tag;
    records[row+1] = constants;
    records[row+3] = 4;
    records[row+4] = 4;
    tags += 1;
    need('{');
    bool more = true;
    while (more && !error) {
        unsigned at = name();
        if (error) return;
        if (enumerator(at) || lookup(at) || alias_type(at) || object_slot(at))
            fail(at, "enumerator conflict");
        if (constants == 64) fail(at, "enumerator limit");
        if (error) return;
        unsigned value = constants - records[row+1];
        records[272+constants] = at + value * 65536;
        constants += 1;
        more = take(',') && token != '}';
    }
    records[row+2] = constants;
    need('}');
    need(';');
}

// At file scope the tag may introduce a definition or a result type.
// 255 means the definition consumed the entire declaration.
static unsigned function_result(bool local) {
    bool external = !local && accept("extern");
    if (accept("void")) return NONE;
    if (!accept("enum")) return integer();
    unsigned at = name();
    if (!error && !local && !external && token == '{') {
        enum_definition(at);
        return 255;
    }
    return 128 + tag_index(at, true);
}
