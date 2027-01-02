
// Named and anonymous integer enumerations. Each original name offset fits in
// 16 bits; store its int value above those bits. Return a one-based index so
// that even the first zero is visible.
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

static void enum_definition(unsigned tag, bool anonymous) {
    unsigned row = 0;
    if (!anonymous) {
        if (find_tag(tag) != 16) fail(tag, "duplicate tag");
        if (tags == 16) fail(tag, "tag limit");
        if (error) return;
        row = tags * 5;
        records[row] = tag;
        records[row+1] = constants;
        records[row+3] = 4;
        records[row+4] = 4;
        tags += 1;
    }
    need('{');
    bool more = true;
    unsigned value = 0;
    while (more && !error) {
        unsigned at = name();
        if (error) return;
        if (enumerator(at) || lookup(at) || alias_type(at) || object_slot(at))
            fail(at, "enumerator conflict");
        if (constants == 64) fail(at, "enumerator limit");
        if (take('=')) {
            if (token != NUMBER || number > 65535) fail(start, "enumerator value limit");
            if (!error) value = number;
            need(NUMBER);
        }
        if (error) return;
        records[272+constants] = at + value * 65536;
        constants += 1;
        more = take(',') && token != '}';
        if (more && value == 65535) fail(start, "enumerator value limit");
        value += 1;
    }
    if (!anonymous) records[row+2] = constants;
    need('}');
    need(';');
}

// At file scope the tag may introduce a definition or a result type.
// Anonymous definitions provide constants without occupying the tag table.
// 255 means the definition consumed the entire declaration.
static unsigned function_result(bool local) {
    bool external = !local && accept("extern");
    if (accept("void")) return NONE;
    if (!accept("enum")) return integer();
    if (token == '{') {
        enum_definition(length, true);
        return 255;
    }
    unsigned at = name();
    if (!error && !local && !external && token == '{') {
        enum_definition(at, false);
        return 255;
    }
    return 128 + tag_index(at, true);
}
