// Host-only observation of the ordinary compiler entry. See compiler/README.md.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
#include <assert.h>
#include <limits.h>
#include <stdio.h>
#include <string.h>
#include "cc.c"  // The ordinary compiler entry is compiled directly.

static const char *input;
static unsigned output_room, log_room;

long have_input(void) { return 1; }
long have_output(void) { return 1; }
long have_log(void) { return 1; }
long read_byte(void) { return *input ? *input++ : -1; }
long write_byte(long byte) {
    if (!output_room) return 1;
    --output_room;
    return putchar((int)byte) == EOF;
}
long write_log_byte(long byte) {
    if (!log_room) return 1;
    --log_room;
    return fputc((int)byte, stderr) == EOF;
}

static void empty_function(void) {
    const struct function_ir *f = &body[0];
    assert(!f->symbol && !f->parameters && !f->count && !f->expression_type && !f->root);
    assert(!f->locals && !f->slots);
    assert(!depth && !op[0] && !type[0] && !origin[0] && !arg[0] && !right[0] && !other[0]);
}

static void check_node(unsigned id, unsigned kind, unsigned result, unsigned at,
                       unsigned operand, unsigned rhs) {
    assert(op[id] == kind && type[id] == result && origin[id] == at);
    assert(arg[id] == operand && right[id] == rhs && !other[id]);
}

// Stop between parsing and generation with one complete definition.
static void parse(const char *caller, unsigned size, unsigned prototypes) {
    assert(strlen(caller) == size);
    length = size;
    assert(fits(size, 0));
    memcpy(workspace, caller, length);
    index_headers();
    object_role();
    next();
    emit(".text\n");
    for (unsigned i = 1; i <= prototypes; ++i) {
        function();
        assert(!error && unit[0].signatures == i && !body[0].root);
        assert(linkage[i] == DECLARED);
        release_function();
        empty_function();
    }
    function();
    assert(!error && token == END && !depth);
}

static void arithmetic(const char *caller) {
    parse(caller, 99, 1);
    assert(names[1] == 34 && params[1] == I64 && results[1] == I64);
    const struct function_ir *f = &body[0];
    assert(f->symbol == 2 && names[2] == 53);
    assert(unit[0].signatures == 2 && params[2] == NONE && results[2] == I64);
    assert(f->count == 6 && f->root == 6 && f->expression_type == I64);
    check_node(1, LITERAL, I32, 81, 1, 0);
    check_node(2, LITERAL, I32, 92, 40, 0);
    check_node(3, CONVERT, I64, 92, 2, 0);
    check_node(4, CALL, I64, 85, 3, 1);
    check_node(5, CONVERT, I64, 81, 1, 0);
    check_node(6, '+', I64, 83, 5, 4);
}

static void filter(const char *caller) {
    parse(caller, 597, 5);
    const struct function_ir *f = &body[0];
    assert(f->symbol == 6 && f->count == 46 && f->root == 46);
    assert(f->locals == 2 && f->slots == 3 && width[1] == 2 && !width[2]);
    assert(!ready[1] && !ready[2] && ready[3] == 1);
    assert(names[5] == 216 && params[5] == U8 && results[5] == U8);
    check_node(15, CALL, I64, 389, 0, 3);
    check_node(16, '=', I64, 382, 15, 3);
    check_node(21, '<', I32, 416, 20, 19);
    check_node(22, LOOP, NONE, 406, 21, 0);
    check_node(23, LOCAL, I64, 444, 3, 0);
    check_node(24, CONVERT, U8, 444, 23, 0);
    check_node(25, '=', U8, 434, 24, 1);
    check_node(26, LOCAL, U8, 478, 1, 0);
    check_node(27, CALL, U8, 468, 26, 5);
    check_node(28, '=', U8, 458, 27, 2);
    check_node(29, LOCAL, U8, 511, 2, 0);
    check_node(30, CONVERT, I64, 511, 29, 0);
    check_node(31, CALL, I64, 500, 30, 4);
    check_node(34, GUARD, I64, 496, 31, 33);
    check_node(37, '}', NONE, 563, 22, 0);
}

static void check_assembly(void) {
    for (unsigned i = 0; i < used; ++i) assert(putchar((int)assembly_byte(i)) != EOF);
}

static void emit_without_source(unsigned imports) {
    const struct function_ir *f = &body[0];
    assert(!logged && used == strlen(".role program\n.text\n"));

    // Destroy the spelling spans, literals and cursor before lowering.
    memset(workspace, '?', length);
    memset(local_names, 0, sizeof local_names);
    memset(base_slot, 0, sizeof base_slot);
    memset(width, 0, sizeof width);
    memset(ready, 0, sizeof ready);
    memset(cell_type, 0, sizeof cell_type);
    pos = start = number = token = 0;
    generate(f);
    assert(!error && !depth);
    for (unsigned i = 1; i <= imports; ++i) assert(linkage[i] == IMPORTED);
    check_assembly();
    size_t reported = fwrite(diagnostics, 1, logged, stderr);
    assert(reported == logged);
}

// A real stream cannot hold UINT_MAX bytes. Exercise the production
// guard directly, including a wrapped sum that would overwrite offset 0.
static void overflow(void) {
    assert(fits(4, SPACE - 4) && !fits(4, SPACE - 3));
    assert(!fits(4, UINT_MAX) && !fits(UINT_MAX, 1));
    assert(!fits(SPACE + 1, 0));
    length = UINT_MAX;
    used = 1;
    workspace[0] = 'x';
    put('!', false);
    assert(error && !strcmp(error, "workspace full") && bad == UINT_MAX);
    assert(workspace[0] == 'x' && length == UINT_MAX && used == 1);
    release_translation();
}

// Inspect the actual lexer spans and live rows just before each release.
// The final literal in the last directory and its call cross the old cut.
static void inventory(const char *input_bytes) {
    assert(strlen(input_bytes) <= SPACE);
    length = (unsigned)strlen(input_bytes);
    memcpy(workspace, input_bytes, length);
    index_headers();
    next();
    emit(".text\n");
    for (unsigned i = 1; i <= 13; ++i) {
        function();
        const struct function_ir *f = &body[0];
        assert(!error && unit[0].signatures == i && f->symbol == i);
        if (i <= 12) {
            assert(f->count == 64 && f->locals == 1 && f->slots == 1);
            assert(op[60] == LITERAL && op[62] == '+' && op[63] == '=');
            if (i == 12) {
                assert(origin[60] > 8192 && arg[60] == 685299);
                const char *literal = strstr(input_bytes, "685299");
                assert(literal && origin[60] == (unsigned)(literal - input_bytes));
            }
        } else {
            assert(f->count == 23 && !f->locals && !f->slots && token == END);
            assert(op[22] == CALL && right[22] == 12 && origin[22] > 8192);
            const char *call_site = strstr(input_bytes, "directory_11()");
            assert(call_site && origin[22] == (unsigned)(call_site - input_bytes));
        }
        generate(f);
        assert(!error && !memcmp(workspace, input_bytes, length));
        release_function();
        empty_function();
    }
    assert(pos == length && used == 22882);
    check_assembly();
}

// Layout alone cannot distinguish pointers to const from unqualified ones
// or a pointer from a long. Check the retained types before release.
static void record_types(const char *source) {
    length = (unsigned)strlen(source);
    assert(fits(length, 0));
    memcpy(workspace, source, length);
    index_headers();
    next();
    keyword("typedef");
    type_alias();
    for (unsigned i = 0; i < 2; ++i) {
        keyword("struct");
        record_definition();
    }
    assert(!error && token == END && tags == 2 && fields == 9);
    const unsigned types[] = {CHAR, U16, CHAR+64+32, CHAR+64, U64+1,
                              BOOL, U64+2+64+32, I64, CHAR};
    for (unsigned i = 0; i < fields; ++i) assert(records[80 + 3*i + 2] == types[i]);
    release_translation();
}

int main(int argc, char **argv) {
    if (argc == 3 && !strcmp(argv[1], "--records")) {
        record_types(argv[2]);
        return 0;
    }
    if (argc == 3 && !strcmp(argv[1], "--inventory")) {
        overflow();
        inventory(argv[2]);
        return 0;
    }
    if (argc == 2) {
        arithmetic(argv[1]);
        emit_without_source(1);
        return 0;
    }
    if (argc == 3 && !strcmp(argv[1], "--filter")) {
        filter(argv[2]);
        emit_without_source(5);
        return 0;
    }
    // Run successive translations in one address space with no test reset.
    for (int i = 1; i < argc; i += 2) {
        const char *capacities = argv[i];
#ifdef CC_HOSTED
        bool preprocess = capacities[0] == 'E';
        if (preprocess) capacities += 1;
#endif
        if (i + 1 >= argc || sscanf(capacities, "%u,%u", &output_room, &log_room) != 2)
            return 2;
        input = argv[i+1];
#ifdef CC_HOSTED
        preprocessing_only = preprocess;
#endif
        long status = stream_main();
        fprintf(stderr, "exit %ld\n", status);
        empty_function();
        assert(!unit[0].signatures && !unit[0].exports && !unit[0].labels && !unit[0].peak);
        assert(!pos && !start && !token && !number && !number_type);
        assert(!file_row && !file_begin && !limit && !line_head && !headers && !visits && !aliases);
        assert(!macros && !expansions && !conditions && !replacement_found);
        assert(!replacement_macro && !replacement_index && !replacement_expanding);
#ifdef CC_HOSTED
        assert(!preprocessing_only);
#endif
        assert(!tags && !fields && !constants);
        assert(!objects && !bss_bytes);
        assert(!length && !used && !logged && !bad && !error);
    }
    return 0;
}
