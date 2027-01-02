/* Hosted wide preprocessing offsets for a compiler-sized source closure.
 * Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
 */
static uint64_t preprocessor_state[464 + FILE_ROWS];
static unsigned macros;
static unsigned expansions;
static unsigned conditions;
static unsigned replacement_found;
static unsigned replacement_macro;
static unsigned replacement_index;
static unsigned replacement_expanding;

static unsigned preprocessor_get(unsigned index) { return preprocessor_state[index]; }
static void preprocessor_set(unsigned index, unsigned value) {
    preprocessor_state[index] = value;
}

static unsigned find_macro(unsigned at, unsigned end) {
    unsigned size = end - at;
    for (unsigned i = 0; i < macros; ++i) {
        unsigned name_at = preprocessor_state[i];
        unsigned name_end = preprocessor_state[64+i];
        if (name_end - name_at != size) continue;
        unsigned j = 0;
        while (j < size && workspace[name_at+j] == workspace[at+j]) { j += 1; }
        if (j == size) return i + 1;
    }
    return 0;
}
