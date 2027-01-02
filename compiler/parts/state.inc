enum { END, NAME, NUMBER };
enum { NONE, BOOL, CHAR, I8, U8, I16, U16, I32, U32, I64, U64 };
enum { DEFINED, DECLARED, IMPORTED, EXPORTED };
enum { LITERAL, CONVERT, PARAM, CALL, NEGATE, SELECT, LOCAL, GUARD, LOOP };

// Stage 0 supports one initialized record table and one zero-filled
// table of unsigned fields. Each has one owner here. All storage is
// static, with one active stream and one active function at a time.
struct translation {
    char request[29];
    unsigned signatures, exports, labels, peak;
};
static struct translation unit[] = {{.request = "#pragma megados role program", 0}};
struct function_ir {
    unsigned symbol, parameters, count, expression_type, root;
    unsigned locals, slots;
};
static struct function_ir body[1];

// Source grows upward and assembly grows downward. Appending a named file
// leaves both existing source offsets and staged assembly in place.
static uint8_t workspace[SPACE];
static uint8_t digits[10];
static unsigned length;
static unsigned used;
static uint8_t diagnostics[4096];
static unsigned logged;
static const char *error;
static unsigned bad;
