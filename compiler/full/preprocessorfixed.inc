
// Pack fixed preprocessing offsets into 16-bit words. The last FILE_ROWS
// words retain the conditional base of each physical source.
static uint8_t preprocessor_state[946];
static unsigned macros;
static unsigned expansions;
static unsigned conditions;
static unsigned replacement_found;
static unsigned replacement_macro;
static unsigned replacement_index;
static unsigned replacement_expanding;

static unsigned preprocessor_get(unsigned index) {
    unsigned at = index * 2;
    return preprocessor_state[at] + preprocessor_state[at+1] * 256;
}
static void preprocessor_set(unsigned index, unsigned value) {
    unsigned at = index * 2;
    preprocessor_state[at] = value - value / 256 * 256;
    preprocessor_state[at+1] = value / 256;
}

static unsigned find_macro(unsigned at, unsigned end) {
    unsigned size = end - at;
    for (unsigned i = 0; i < macros; ++i) {
        unsigned name_at = preprocessor_state[i*2] + preprocessor_state[i*2+1] * 256;
        unsigned end_at = (64+i) * 2;
        unsigned name_end = preprocessor_state[end_at] + preprocessor_state[end_at+1] * 256;
        if (name_end - name_at != size) continue;
        unsigned j = 0;
        while (j < size && workspace[name_at+j] == workspace[at+j]) { j += 1; }
        if (j == size) return i + 1;
    }
    return 0;
}
