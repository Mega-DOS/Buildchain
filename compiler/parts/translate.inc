
// The zero-argument stream accepts one exact first-line request. Never
// splice or renumber the source. AS owns the ordinary program record.
static void object_role(void) {
    const char *request = "#pragma megados role program";
    unsigned i = 0;
    while (request[i] && i < length && source[i] == request[i]) { i += 1; }
    if (i < 7) return;  // No leading #pragma. Keep the legacy stream.
    if (request[i] || i == length || (source[i] != 10 && source[i] != 13)) {
        fail(i, "expected #pragma megados role program");
        return;
    }
    pos = i;
    emit(".role program\n");
}

static void translate(void) {
    object_role();
    next();
    emit(".text\n");
    while (!error && token != END) {
        unsigned root = function();
        if (!error && root) generate(root);
        if (count > peak) peak = count;
        count = 0;
    }
    if (!exports) fail(length, "missing entry");
    if (!error) {
        report("source=");
        decimal(length, true);
        report(" assembly=");
        decimal(used, true);
        report(" peak_nodes=");
        decimal(peak, true);
        report("\r\ncompiled\r\n");
    }
}

long stream_main(void) {
    if (!have_input() || !have_output() || !have_log()) return 2;
    long c = read_byte();
    while (c >= 0 && !error) {
        if (!c || c > 126 || (c < 32 && (c < 9 || c > 13))) fail(length, "invalid byte");
        else if (length == SOURCE) fail(length, "source limit");
        else {
            source[length] = c;
            length += 1;
            c = read_byte();
        }
    }
    if (c < -1) fail(length, "read failed");
    if (!error) translate();
    unsigned i = 0;
    while (!error && i < used) {
        if (write_byte(assembly[i])) fail(length, "output full");
        i += 1;
    }
    // A failed translation must not mix partial success records with
    // the single first diagnostic. Both streams are private until exit.
    if (error) {
        logged = 0;
        report("byte ");
        decimal(bad, true);
        report(" - ");
        report(error);
        report("\r\n");
    }
    for (unsigned j = 0; j < logged; ++j) {
        if (write_log_byte(diagnostics[j])) return 2;
    }
    return error ? 1 : 0;
}
