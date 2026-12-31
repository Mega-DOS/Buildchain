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
    assert(!depth && !op[0] && !type[0] && !origin[0] && !arg[0] && !right[0] && !other[0]);
}

static void check_node(unsigned id, unsigned kind, unsigned result, unsigned at,
                       unsigned operand, unsigned rhs) {
    assert(op[id] == kind && type[id] == result && origin[id] == at);
    assert(arg[id] == operand && right[id] == rhs && !other[id]);
}

// The exact ordinary.py caller. Stop between parsing and generation.
static void trace(const char *caller) {
    assert(strlen(caller) == 99);
    length = 99;
    memcpy(source, caller, length);
    object_role();
    next();
    emit(".text\n");
    function();
    assert(!error && unit[0].signatures == 1 && !body[0].root);
    assert(names[1] == 34 && params[1] == I64 && results[1] == I64 && linkage[1] == DECLARED);
    release_function();
    empty_function();
    function();
    const struct function_ir *f = &body[0];
    assert(!error && token == END && !depth && f->symbol == 2 && names[2] == 53);
    assert(unit[0].signatures == 2 && params[2] == NONE && results[2] == I64);
    assert(f->count == 6 && f->root == 6 && f->expression_type == I64);
    check_node(1, LITERAL, I32, 81, 1, 0);
    check_node(2, LITERAL, I32, 92, 40, 0);
    check_node(3, CONVERT, I64, 92, 2, 0);
    check_node(4, CALL, I64, 85, 3, 1);
    check_node(5, CONVERT, I64, 81, 1, 0);
    check_node(6, '+', I64, 83, 5, 4);
    assert(!logged && used == strlen(".role program\n.text\n"));

    // Destroy the spelling spans, literals and cursor before lowering.
    memset(source, '?', sizeof source);
    pos = start = number = token = 0;
    generate(f);
    assert(!error && !depth && linkage[1] == IMPORTED);
    size_t written = fwrite(assembly, 1, used, stdout);
    size_t reported = fwrite(diagnostics, 1, logged, stderr);
    assert(written == used && reported == logged);
}

int main(int argc, char **argv) {
    if (argc == 2) {
        trace(argv[1]);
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
