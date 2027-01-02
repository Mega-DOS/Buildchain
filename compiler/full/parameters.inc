
// Signature bytes run from the low end of params[fn], one per position.
// NONE terminates the list. Reuse the field type codes for complete tags,
// pointers and const pointees.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
static unsigned parameter_type(void) {
    bool qualified = accept("const");
    if (!qualified && accept("enum")) return 128 + tag_index(name(), true);
    if (word("char")) {
        next();
        if (accept("const")) qualified = true;
        if (take('*')) return CHAR + 32 + (qualified ? 64 : 0);
        if (qualified) fail(start, "expected pointer");
        return CHAR;
    }
    if (!accept("struct")) {
        if (qualified) fail(start, "expected struct");
        return integer();
    }
    unsigned t = U64 + 1 + tag_index(name(), false);
    if (accept("const")) qualified = true;
    if (take('*')) return t + 32 + (qualified ? 64 : 0);
    // Static declarations also use this parser. Until their type can
    // carry a top-level qualifier, reject it before any writable decay.
    if (qualified) fail(start, "expected pointer");
    return t;
}

static uint64_t parameter_list(void) {
    struct function_ir *f = &body[0];
    if (accept("void")) return NONE;
    uint64_t types = 0;
    uint64_t place = 1;
    bool more = true;
    while (more && !error) {
        if (f->parameters == 5) { fail(start, "parameter limit"); return 0; }
        unsigned t = parameter_type();
        if (error) return 0;
        unsigned at = SPACE;
        if (token == NAME) {
            at = declarator();
            if (local_index(at)) fail(at, "duplicate parameter");
        }
        if (error) return 0;
        unsigned i = f->parameters + 1;
        f->parameters = i;
        f->locals = i;
        local_names[i] = at;
        base_slot[i] = i;
        width[i] = 0;
        cell_type[i] = value_type(t);
        ready[i] = 1;
        types = types + place * t;
        place = place << 8;
        more = take(',');
    }
    f->slots = f->parameters;
    return types;
}

// Only a pair of unsigned int fields is supported by value at a call.
// These occupy bytes 0..3 and 4..7 of one SysV INTEGER eightbyte.
static bool unsupported_record(uint64_t types, bool definition) {
    while (types) {
        unsigned t = types & 255;
        if (t > U64 && t < 32) {
            unsigned row = (t - U64 - 1) * 5;
            unsigned i = records[row+1];
            if (definition || records[row+2] != i + 6 ||
                records[i+2] != U32 || records[i+5] != U32) return true;
        }
        types = types >> 8;
    }
    return false;
}

static void definition_parameters(unsigned at, uint64_t types) {
    if (unsupported_record(types, true)) fail(at, "unsupported record parameter");
    for (unsigned i = 1; i <= body[0].parameters; ++i) {
        if (local_names[i] == SPACE) fail(at, "missing parameter name");
    }
}

// Parse only in a record argument position. Check the exact expected
// tag, then keep both unsigned words on one typed row.
static unsigned pair_literal(unsigned t) {
    unsigned id = node('{', t, start);
    if (!id) return 0;
    need('(');
    keyword("struct");
    if (token != NAME || !same(records[(t-U64-1)*5], start))
        fail(start, "incompatible record");
    need(NAME);
    need(')');
    need('{');
    arg[id] = number;
    need(NUMBER);
    need(',');
    right[id] = number;
    need(NUMBER);
    if (token == ',') next();
    need('}');
    return id;
}

// Conversion and list construction run separately at the deepest parser
// level. Keep their fixed frames out of one another's call paths.
static unsigned argument(unsigned value, uint64_t types, unsigned list) {
    if (error) return 0;
    types = value_type(types & 255);
    if (op[list] == ',' && other[list] == 4) {
        // AS can only load R8 from a signed 32-bit immediate. Accept
        // literals whose bits already represent the destination value.
        if (op[value] != LITERAL || type[value] > U64 || arg[value] > 2147483647 ||
            types < I32 || types > U64) {
            fail(origin[value], "unsupported fifth argument");
            return 0;
        }
        return value;
    }
    return convert(value, types);
}

// One operand needs no list. Each additional comma row points back to
// the preceding operands, right to this value and other to its position.
static unsigned append_argument(unsigned list, unsigned value) {
    if (!list) return value;
    unsigned id = node(',', type[value], origin[value]);
    if (id) {
        arg[id] = list;
        right[id] = value;
        other[id] = op[list] == ',' ? other[list] + 1 : 2;
    }
    return id;
}
