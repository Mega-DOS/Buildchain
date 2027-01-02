
// The zero-argument stream accepts one exact first-line request. Never
// splice or renumber the source. AS owns the ordinary program record.
static void object_role(void) {
    const char *request = unit[0].request;
    unsigned i = 0;
    while (request[i] && i < limit && workspace[i] == request[i]) { i += 1; }
    if (i < 7) return;  // No leading #pragma. Keep the legacy stream.
    if (request[i] || i == limit || (workspace[i] != 10 && workspace[i] != 13)) {
        fail(i, "expected #pragma megados role program");
        return;
    }
    pos = i;
    emit(".role program\n");
}

static void translate(void) {
    struct translation *u = &unit[0];
    struct function_ir *f = &body[0];
    index_headers();
    if (error) return;
    check_splices();
    if (error) return;
    object_role();
    next();
    emit(".text\n");
    // Only switch files between complete top-level declarations.
    while (!error && (token != END || file_row)) {
        if (token == END) {
            resume_file();
            next();
        } else if (token == '#' && files[2] < length) {
            directive();
            next();
        } else if (accept("typedef")) {
            type_alias();
        } else if (accept("struct")) {
            record_definition();
        } else function();
        if (!error && f->symbol &&
            (linkage[f->symbol] == DEFINED || linkage[f->symbol] == EXPORTED)) generate(f);
        if (f->count > u->peak) u->peak = f->count;
        release_function();
    }
    if (!error) finalize_references();
    if (!u->exports) fail(files[2], "missing entry");
    if (!error) {
        report("source=");
        decimal(length, true);
        report(" assembly=");
        decimal(used, true);
        report(" peak_nodes=");
        decimal(u->peak, true);
        report("\r\ncompiled\r\n");
    }
}

// Only the live prefixes of the source, signatures, IR and staged
// streams are readable. No release depends on the monitor reloading BSS.
static void release_translation(void) {
    struct translation *u = &unit[0];
    release_function();
    for (unsigned i = 1; i <= u->signatures; ++i) {
        internal_linkage[i] = 0;
        referenced[i] = 0;
        linkage[i] = 0;
    }
    u->signatures = 0;
    u->exports = 0;
    u->labels = 0;
    u->peak = 0;
    file_row = 0;
    file_begin = 0;
    limit = 0;
    line_head = 0;
    headers = 0;
    visits = 0;
    aliases = 0;
    tags = 0;
    fields = 0;
    constants = 0;
    objects = 0;
    bss_bytes = 0;
    length = 0;
    pos = 0;
    start = 0;
    token = END;
    number = 0;
    number_type = NONE;
    used = 0;
    logged = 0;
    error = nullptr;
    bad = 0;
}

static long compile_stream(void) {
    if (!have_input() || !have_output() || !have_log()) return 2;
    long c = read_byte();
    while (c >= 0 && !error) {
        if (!c || c > 126 || (c < 32 && c != 30 && (c < 9 || c > 13))) fail(length, "invalid byte");
        else if (!fits(length, 1)) fail(length, "workspace full");
        else {
            workspace[length] = c;
            length += 1;
            c = read_byte();
        }
    }
    if (c < -1) fail(length, "read failed");
    if (!error) translate();
    unsigned i = 0;
    while (!error && i < used) {
        if (write_byte(workspace[length+i])) fail(length, "output full");
        i += 1;
    }
    // A failed translation must not mix partial success records with
    // the single first diagnostic. Both streams are private until exit.
    if (error) {
        logged = 0;
        location();
        report(" - ");
        report(error);
        report("\r\n");
    }
    for (unsigned j = 0; j < logged; ++j) {
        if (write_log_byte(diagnostics[j])) return 2;
    }
    return error ? 1 : 0;
}

long stream_main(void) {
    long status = compile_stream();
    release_translation();
    return status;
}
