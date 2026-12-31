// Host-only observation of the joined source. See compiler/README.md.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <cc.c>  // Generated in this test's private include directory.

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
    assert(!f->symbol && !f->formal && !f->count && !f->expression_type && !f->root);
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
    memcpy(source, caller, length);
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

static void emit_without_source(unsigned imports) {
    const struct function_ir *f = &body[0];
    assert(!logged && used == strlen(".role program\n.text\n"));

    // Destroy the spelling spans, literals and cursor before lowering.
    memset(source, '?', sizeof source);
    memset(local_names, 0, sizeof local_names);
    memset(base_slot, 0, sizeof base_slot);
    memset(width, 0, sizeof width);
    memset(ready, 0, sizeof ready);
    memset(cell_type, 0, sizeof cell_type);
    pos = start = number = token = 0;
    generate(f);
    assert(!error && !depth);
    for (unsigned i = 1; i <= imports; ++i) assert(linkage[i] == IMPORTED);
    size_t written = fwrite(assembly, 1, used, stdout);
    size_t reported = fwrite(diagnostics, 1, logged, stderr);
    assert(written == used && reported == logged);
}

int main(int argc, char **argv) {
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
        if (i + 1 >= argc || sscanf(argv[i], "%u,%u", &output_room, &log_room) != 2) return 2;
        input = argv[i+1];
        long status = stream_main();
        fprintf(stderr, "exit %ld\n", status);
        empty_function();
        assert(!unit[0].signatures && !unit[0].exports && !unit[0].labels && !unit[0].peak);
        assert(!pos && !start && !token && !number && !number_type);
        assert(!length && !used && !logged && !bad && !error);
    }
    return 0;
}
