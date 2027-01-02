/* Expressions copied from the production compiler, with small public callers.
 * Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
 */
unsigned compiler_padded(unsigned size, unsigned alignment) {
    unsigned rem = size % alignment;
    if (!rem) return size;
    unsigned extra = alignment - rem;
    if (size > 4294967295u - extra) return 0;
    return size + extra;
}

unsigned compiler_literal_overflow(unsigned number, unsigned d) {
    return number > (4294967295u - d) / 10;
}

unsigned long compiler_advance_type_place(unsigned long place) {
    return place << 8;
}

unsigned long compiler_drop_type(unsigned long types) {
    return types >> 8;
}

unsigned compiler_first_type(unsigned long types) {
    return types & 255;
}
