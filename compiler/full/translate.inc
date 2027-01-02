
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
    if (named_source()) limit = files[2];
    else index_headers();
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
        } else if (token == '#' && (named_source() || files[2] < length)) {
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

// Emit one normalized separator between preprocessing tokens. Each token's
// original bytes still come from the active root, include or macro slice.
#ifdef CC_HOSTED
static void preprocess_translation(void) {
    if (named_source()) limit = files[2];
    else index_headers();
    if (error) return;
    check_splices();
    if (error) return;
    preprocessing_only = true;
    next();
    bool first = true;
    while (!error && (token != END || file_row)) {
        if (token == END) {
            resume_file();
            next();
        } else if (token == '#' && (named_source() || files[2] < length)) {
            directive();
            next();
        } else {
            if (!first) put(' ', false);
            for (unsigned i = start; i < pos; ++i) put(workspace[i], false);
            first = false;
            next();
        }
    }
    if (!error) {
        put(10, false);
        report("source=");
        decimal(length, true);
        report(" assembly=");
        decimal(used, true);
        report(" peak_nodes=0\r\ncompiled\r\n");
    }
}
#endif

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
    files[0] = 0;
    file_row = 0;
    file_begin = 0;
    limit = 0;
    line_head = 0;
    headers = 0;
    visits = 0;
    macros = 0;
    expansions = 0;
    conditions = 0;
    replacement_found = 0;
    replacement_macro = 0;
    replacement_index = 0;
    replacement_expanding = false;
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
    preprocessing_only = false;
    used = 0;
    logged = 0;
    error = nullptr;
    bad = 0;
}

static void read_counted_source(void) {
    long c = read_byte();
    while (c >= 0 && !error) {
        if (!source_byte(c)) fail(length, "invalid byte");
        else if (!fits(length, 1)) fail(length, "workspace full");
        else {
            workspace[length] = c;
            length += 1;
            c = read_byte();
        }
    }
    if (c < -1) fail(length, "read failed");
}

static long compile_stream(void) {
    if (!have_input() || !have_output() || !have_log()) return 2;
    initialize_opcodes();
    if (!named_source()) read_counted_source();
    if (!error) {
#ifdef CC_HOSTED
        if (preprocessing_only) preprocess_translation();
        else translate();
#else
        translate();
#endif
    }
    unsigned i = 0;
    while (!error && i < used) {
        if (write_byte(assembly_byte(i))) fail(length, "output full");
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
