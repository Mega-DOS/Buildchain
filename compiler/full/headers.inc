
// The counted stream can supply the main file followed by RS H LF
// and zero or more (name LF, original header, RS) records. A host adapter
// can instead acquire named files as the same directive parser enters them.
// See README.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
//
// One row per file: name, first byte, exclusive end, state, parent row,
// resume offset. Row zero holds the main file, with its name field
// set to 1 for named input. State 1 means active,
// state 2 means #pragma once was seen (even on the current traversal).
static unsigned file_row;
static unsigned headers;
static unsigned visits;

static bool named_source(void) { return files[0] == 1; }

// Named files share boundaries. Marks beyond SPACE distinguish a file's
// end from the first byte of the next file stored in the workspace.
static unsigned source_mark(unsigned at) {
    return named_source() && at == limit ? SPACE + 1 + file_row : at;
}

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
    if (first) fail(source_mark(i), "invalid header name");
    return i;
}

static unsigned find_header(unsigned at, unsigned size) {
    for (unsigned i = 1; i <= headers; ++i) {
        unsigned row = i * FILE_WORDS;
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
    initialize_opcodes();
    limit = separator(0);
    files[2] = limit;
    if (limit == length) return;
    if (length - limit < 3 || workspace[limit+1] != 'H' || workspace[limit+2] != 10) {
        fail(limit, "invalid byte");
        return;
    }
    unsigned at = limit + 3;
    while (at < length && !error) {
        if (headers == FILE_ROWS - 1) { fail(at, "header limit"); return; }
        unsigned end = path_end(at, length);
        if (error) return;
        if (end == length || workspace[end] != 10) { fail(end, "expected header newline"); return; }
        if (find_header(at, end - at)) { fail(at, "duplicate header"); return; }
        headers += 1;
        unsigned row = headers * FILE_WORDS;
        files[row] = at;
        files[row+1] = end + 1;
        at = separator(end + 1);
        if (at == length) { fail(at, "incomplete header"); return; }
        files[row+2] = at;
        files[row+3] = 0;
        at += 1;
    }
}

// Enter a syntactically complete include selected by the preprocessor.
// The adapter behind source_header supplies either a framed or named file.
static bool enter_header(unsigned at, unsigned size, unsigned mark) {
    unsigned row = source_header(at, size, mark);
    if (error) return false;
    if (files[row+3] == 2) return false;
    if (files[row+3] == 1) { fail(mark, "recursive include"); return false; }
    // Bound repeated visits even in a branching, acyclic include graph.
    if (visits == 32) { fail(mark, "include limit"); return false; }
    visits += 1;
    files[row+3] = 1;
    files[row+4] = file_row;
    files[row+5] = pos;
    file_row = row;
    file_begin = files[row+1];
    pos = file_begin;
    limit = files[row+2];
    check_splices();
    return !error;
}

static void resume_file(void) {
    if (files[file_row+3] == 1) files[file_row+3] = 0;
    pos = files[file_row+5];
    file_row = files[file_row+4];
    file_begin = files[file_row+1];
    limit = files[file_row+2];
}

// Token lookahead can return from an included file before a later semantic
// check reports an earlier byte. Recover the owning file from stable ranges.
static unsigned source_row(unsigned at) {
    if (at > SPACE) return at - SPACE - 1;
    if (at >= files[file_row+1] && at < files[file_row+2]) return file_row;
    for (unsigned i = 0; i <= headers; ++i) {
        unsigned row = i * FILE_WORDS;
        if (at >= files[row+1] && at < files[row+2]) return row;
    }
    return file_row;
}

static void location(void) {
    unsigned row = source_row(bad);
    if (!named_source() && row) {
        report("header ");
        for (unsigned i = files[row]; i < files[row+1] - 1; ++i) put(workspace[i], true);
        report(" byte ");
        decimal(bad - files[row+1], true);
    } else {
        report("byte ");
        decimal(bad, true);
    }
}
