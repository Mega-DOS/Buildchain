
// The counted stream can supply the main file followed by RS H LF
// and zero or more (name LF, original header, RS) records. A host adapter
// can instead acquire named files as the same directive parser enters them.
// See README.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
//
// One row per file: name, first byte, exclusive end, state, parent row,
// resume offset. Row zero holds the main file, with its name field
// set to 1 for named input. State 1 means active,
// state 2 means #pragma once was seen (even on the current traversal).
static uint64_t files[9 * 6];
static unsigned file_row;
static unsigned headers;
static unsigned visits;

static bool named_source(void) { return files[0] == 1; }

// C splices lines before recognizing comments. Until we can do that,
// refuse the physical backslash before any directive or trivia can
// hide it. Check only the file being entered, never the record framing.
static void check_splices(void) {
    for (unsigned i = file_begin; i + 1 < limit; ++i) {
        if (workspace[i] == 92 && (workspace[i+1] == 10 || workspace[i+1] == 13)) {
            fail(i, "unsupported line splice");
            return;
        }
    }
}

static bool path_char(unsigned c) {
    return letter(c) || digit(c) || c == '.' || c == '-' || c == '/';
}

// Names are exact relative keys. No empty components or leading dots.
static unsigned path_end(unsigned at, unsigned stop) {
    unsigned i = at;
    bool first = true;
    while (i < stop && path_char(workspace[i])) {
        unsigned c = workspace[i];
        if (first && (c == '/' || c == '.')) fail(i, "invalid header name");
        if (i - at == 63) fail(i, "header name limit");
        if (error) return i;
        first = c == '/';
        i += 1;
    }
    if (first) fail(i, "invalid header name");
    return i;
}

static unsigned find_header(unsigned at, unsigned size) {
    for (unsigned i = 1; i <= headers; ++i) {
        unsigned row = i * 6;
        unsigned key = files[row];
        if (key + size + 1 == files[row+1]) {
            unsigned j = 0;
            while (j < size && workspace[key+j] == workspace[at+j]) { j += 1; }
            if (j == size) return row;
        }
    }
    return 0;
}

static unsigned separator(unsigned at) {
    while (at < length && workspace[at] != 30) { at += 1; }
    return at;
}

static void index_headers(void) {
    limit = separator(0);
    files[2] = limit;
    if (limit == length) return;
    if (length - limit < 3 || workspace[limit+1] != 'H' || workspace[limit+2] != 10) {
        fail(limit, "invalid byte");
        return;
    }
    unsigned at = limit + 3;
    while (at < length && !error) {
        if (headers == 8) { fail(at, "header limit"); return; }
        unsigned end = path_end(at, length);
        if (error) return;
        if (end == length || workspace[end] != 10) { fail(end, "expected header newline"); return; }
        if (find_header(at, end - at)) { fail(at, "duplicate header"); return; }
        headers += 1;
        unsigned row = headers * 6;
        files[row] = at;
        files[row+1] = end + 1;
        at = separator(end + 1);
        if (at == length) { fail(at, "incomplete header"); return; }
        files[row+2] = at;
        files[row+3] = 0;
        at += 1;
    }
}

static void blanks(void) {
    while (peek() == ' ' || peek() == 9) { pos += 1; }
}

static void directive_word(void) {
    blanks();
    unsigned at = pos;
    while (letter(peek()) || digit(peek())) { pos += 1; }
    if (pos - at > 31) fail(at, "identifier limit");
    start = at;
    token = NAME;
}

static void finish_line(void) {
    blanks();
    if (peek() == '/' && pos + 1 < limit && workspace[pos+1] == '/') {
        while (pos < limit && peek() != 10 && peek() != 13) { pos += 1; }
    }
    if (pos < limit && peek() != 10 && peek() != 13) fail(pos, "extra directive text");
}

static void directive(void) {
    unsigned mark = start;
    if (!line_head) { fail(mark, "misplaced directive"); return; }
    directive_word();
    if (file_row && word("pragma")) {
        directive_word();
        if (!word("once")) fail(mark, "unsupported pragma");
        finish_line();
        if (!error) files[file_row+3] = 2;
        return;
    }
    if (!word("include")) { fail(mark, "unsupported directive"); return; }
    blanks();
    unsigned close = peek() == '<' ? '>' : '"';
    if (peek() != '<' && peek() != '"') { fail(pos, "expected header name"); return; }
    pos += 1;
    unsigned at = pos;
    pos = path_end(at, limit);
    if (error) return;
    if (peek() != close) { fail(pos, "expected header delimiter"); return; }
    unsigned size = pos - at;
    pos += 1;
    finish_line();
    if (error) return;
    unsigned row = source_header(at, size, mark);
    if (error) return;
    if (files[row+3] == 2) return;
    if (files[row+3] == 1) { fail(mark, "recursive include"); return; }
    // Bound repeated visits even in a branching, acyclic include graph.
    if (visits == 32) { fail(mark, "include limit"); return; }
    visits += 1;
    files[row+3] = 1;
    files[row+4] = file_row;
    files[row+5] = pos;
    file_row = row;
    file_begin = files[row+1];
    pos = file_begin;
    limit = files[row+2];
    check_splices();
}

static void resume_file(void) {
    if (files[file_row+3] == 1) files[file_row+3] = 0;
    pos = files[file_row+5];
    file_row = files[file_row+4];
    file_begin = files[file_row+1];
    limit = files[file_row+2];
}

static void location(void) {
    if (!named_source() && file_row && bad >= file_begin && bad <= limit) {
        report("header ");
        for (unsigned i = files[file_row]; i < file_begin - 1; ++i) put(workspace[i], true);
        report(" byte ");
        decimal(bad - file_begin, true);
    } else {
        report("byte ");
        decimal(bad, true);
    }
}
