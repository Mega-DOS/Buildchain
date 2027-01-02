
// Integrated preprocessing for the production token stream. Replacement
// lists remain slices of the original files, so diagnostics and named-file
// evidence keep their physical identities. See README.md.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
static uint8_t preprocessor_state[946];
static unsigned macros;
static unsigned expansions;
static unsigned conditions;
static unsigned replacement_found;
static unsigned replacement_macro;
static unsigned replacement_index;
static unsigned replacement_expanding;

// Every saved source offset is below the 40,960-byte workspace limit.
// Pack state into one narrow array to preserve Stage 0's wide-array slots.
// Each item uses two bytes: macro names, name ends, replacements, replacement
// ends and live flags start at words 0, 64, 128, 192 and 256. Expansion
// cursors, limits, begins, files and macro indices start at 320..384 in steps
// of 16. Conditional parents, values, live flags and else flags use 400..448;
// the nine physical-file conditional bases start at 464.
static unsigned preprocessor_get(unsigned index) {
    unsigned at = index * 2;
    return preprocessor_state[at] + preprocessor_state[at+1] * 256;
}
static void preprocessor_set(unsigned index, unsigned value) {
    unsigned at = index * 2;
    preprocessor_state[at] = value - value / 256 * 256;
    preprocessor_state[at+1] = value / 256;
}

static unsigned find_macro(unsigned at, unsigned end) {
    unsigned size = end - at;
    for (unsigned i = 0; i < macros; ++i) {
        unsigned name_at = preprocessor_state[i*2] + preprocessor_state[i*2+1] * 256;
        unsigned end_at = (64+i) * 2;
        unsigned name_end = preprocessor_state[end_at] + preprocessor_state[end_at+1] * 256;
        if (name_end - name_at != size) continue;
        unsigned j = 0;
        while (j < size && workspace[name_at+j] == workspace[at+j])
            { j += 1; }
        if (j == size) return i + 1;
    }
    return 0;
}

static void directive_space(void) {
    bool more = true;
    while (more && !error) {
        while (peek() == ' ' || peek() == 9) { pos += 1; }
        more = false;
        if (peek() == '/' && pos + 1 < limit && workspace[pos+1] == '*') {
            unsigned at = pos;
            pos += 2;
            while (pos + 1 < limit &&
                   !(peek() == '*' && workspace[pos+1] == '/') &&
                   peek() != 10 && peek() != 13) { pos += 1; }
            if (pos + 1 >= limit || peek() == 10 || peek() == 13)
                fail(at, "unterminated directive comment");
            else {
                pos += 2;
                more = true;
            }
        }
    }
}

static void directive_name(void) {
    directive_space();
    unsigned at = pos;
    if (letter(peek())) {
        pos += 1;
        while (letter(peek()) || digit(peek())) { pos += 1; }
    }
    if (pos - at > 31) fail(at, "identifier limit");
    start = at;
    token = NAME;
}

static void directive_end(void) {
    directive_space();
    if (error) return;
    if (peek() == '/' && pos + 1 < limit && workspace[pos+1] == '/') {
        while (pos < limit && peek() != 10 && peek() != 13) { pos += 1; }
    }
    if (pos < limit && peek() != 10 && peek() != 13)
        fail(pos, "extra directive text");
}

static void directive(void) {
    unsigned mark = start;
    if (!line_head) { fail(mark, "misplaced directive"); return; }
    directive_name();
    bool ifdef = word("ifdef");
    bool ifndef = word("ifndef");
    bool otherwise = word("else");
    bool endif = word("endif");

    if (ifdef || ifndef) {
        directive_name();
        unsigned at = start;
        unsigned end = pos;
        if (at == end) { fail(at, "expected macro name"); return; }
        directive_end();
        if (error) return;
        if (conditions == 16) { fail(at, "conditional limit"); return; }
        bool parent = !conditions || preprocessor_get(432+conditions-1);
        unsigned found = find_macro(at, end);
        bool value = found && preprocessor_get(256+found-1);
        if (ifndef) value = !value;
        preprocessor_set(400+conditions, parent);
        preprocessor_set(416+conditions, value);
        preprocessor_set(432+conditions, parent && value);
        preprocessor_set(448+conditions, false);
        conditions += 1;
        return;
    }

    if (otherwise || endif) {
        directive_end();
        if (error) return;
        unsigned base = preprocessor_get(464 + file_row / 6);
        if (conditions == base) { fail(mark, "unmatched conditional"); return; }
        if (endif) {
            conditions = conditions - 1;
            return;
        }
        unsigned index = conditions - 1;
        if (preprocessor_get(448+index)) {
            fail(mark, "duplicate else");
            return;
        }
        preprocessor_set(448+index, true);
        preprocessor_set(432+index,
            preprocessor_get(400+index) &&
            !preprocessor_get(416+index));
        return;
    }

    bool active = !conditions || preprocessor_get(432+conditions-1);
    if (!active) {
        while (pos < limit && peek() != 10 && peek() != 13) { pos += 1; }
        return;
    }

    bool define = word("define");
    bool undefine = word("undef");
    if (define || undefine) {
        directive_name();
        unsigned at = start;
        unsigned end = pos;
        if (at == end) { fail(at, "expected macro name"); return; }
        if (define && peek() == '(') {
            fail(at, "function-like macro unsupported");
            return;
        }
        if (undefine) {
            directive_end();
            if (error) return;
            unsigned found = find_macro(at, end);
            if (found) preprocessor_set(256+found-1, false);
            return;
        }
        while (peek() == ' ' || peek() == 9) { pos += 1; }
        unsigned replacement = pos;
        while (pos < limit && peek() != 10 && peek() != 13) { pos += 1; }
        unsigned replacement_end = pos;
        unsigned source_end = limit;
        unsigned source_head = line_head;
        pos = replacement;
        limit = replacement_end;
        raw_next();
        while (token != END && !error) { raw_next(); }
        pos = replacement_end;
        limit = source_end;
        line_head = source_head;
        if (error) return;
        unsigned found = find_macro(at, end);
        unsigned index = 0;
        if (found) {
            index = found - 1;
            if (preprocessor_get(256+index)) {
                fail(at, "macro redefinition");
                return;
            }
        } else {
            if (macros == 64) { fail(at, "macro limit"); return; }
            index = macros;
            macros += 1;
        }
        preprocessor_set(index, at);
        preprocessor_set(64+index, end);
        preprocessor_set(128+index, replacement);
        preprocessor_set(192+index, replacement_end);
        preprocessor_set(256+index, true);
        return;
    }

    if (word("include")) {
        directive_space();
        if (error) return;
        unsigned close = peek() == '<' ? '>' : '"';
        if (peek() != '<' && peek() != '"') {
            fail(pos, "expected header name");
            return;
        }
        pos += 1;
        unsigned at = pos;
        pos = path_end(at, limit);
        if (error) return;
        if (peek() != close) { fail(pos, "expected header delimiter"); return; }
        unsigned size = pos - at;
        pos += 1;
        directive_end();
        if (error) return;
        if (enter_header(at, size, mark))
            preprocessor_set(464 + file_row / 6, conditions);
        return;
    }

    if (file_row && word("pragma")) {
        directive_name();
        if (!word("once")) fail(mark, "unsupported pragma");
        directive_end();
        if (!error) files[file_row+3] = 2;
        return;
    }
    fail(mark, "unsupported directive");
}

static void inactive_next(void) {
    token = END;
    bool head = pos == file_begin;
    while (pos < limit && !error) {
        unsigned c = peek();
        if (c == 10 || c == 13) {
            pos += 1;
            head = true;
        } else if (head && (c == ' ' || c == 9)) pos += 1;
        else if (c == '/' && pos + 1 < limit && workspace[pos+1] == '/') {
            pos += 2;
            while (pos < limit && peek() != 10 && peek() != 13) { pos += 1; }
        } else if (c == '/' && pos + 1 < limit && workspace[pos+1] == '*') {
            unsigned at = pos;
            pos += 2;
            while (pos + 1 < limit && !(peek() == '*' && workspace[pos+1] == '/')) {
                if (peek() == 10 || peek() == 13) head = true;
                pos += 1;
            }
            if (pos + 1 >= limit) fail(at, "unterminated comment");
            else pos += 2;
        } else if (c == '"' || c == 39) {
            unsigned quote = c;
            head = false;
            pos += 1;
            while (pos < limit && peek() != quote && peek() != 10 && peek() != 13) {
                if (peek() == 92 && pos + 1 < limit) pos += 1;
                pos += 1;
            }
            if (pos < limit && peek() == quote) pos += 1;
        } else if (head && c == '#') {
            line_head = true;
            start = pos;
            pos += 1;
            token = '#';
            return;
        } else {
            head = false;
            pos += 1;
        }
    }
}

// The parser sees active, macro-expanded tokens. Includes still return an
// end token so the translation loop changes files between declarations.
static void next(void) {
    token = END;
    while (!error) {
        if (conditions && !preprocessor_get(432+conditions-1)) inactive_next();
        else raw_next();
        if (error) return;
        if (token == END) {
            if (expansions) {
                expansions = expansions - 1;
                pos = preprocessor_get(320+expansions);
                limit = preprocessor_get(336+expansions);
                file_begin = preprocessor_get(352+expansions);
                file_row = preprocessor_get(368+expansions);
                continue;
            }
            if (conditions != preprocessor_get(464 + file_row / 6))
                fail(limit, "unterminated conditional");
            return;
        }
        if ((named_source() || files[2] < length) && token == NAME) {
            replacement_found = find_macro(start, pos);
            if (replacement_found && preprocessor_get(256+replacement_found-1)) {
                replacement_macro = replacement_found - 1;
                replacement_expanding = false;
                replacement_index = 0;
                while (replacement_index < expansions) {
                    if (preprocessor_get(384+replacement_index) == replacement_macro)
                        replacement_expanding = true;
                    replacement_index += 1;
                }
                if (!replacement_expanding) {
                    if (expansions == 16) {
                        fail(start, "macro expansion limit");
                        return;
                    }
                    preprocessor_set(320+expansions, pos);
                    preprocessor_set(336+expansions, limit);
                    preprocessor_set(352+expansions, file_begin);
                    preprocessor_set(368+expansions, file_row);
                    preprocessor_set(384+expansions, replacement_macro);
                    expansions += 1;
                    pos = preprocessor_get(128+replacement_macro);
                    limit = preprocessor_get(192+replacement_macro);
                    file_begin = limit + 1;
                    continue;
                }
            }
        }
        return;
    }
}
