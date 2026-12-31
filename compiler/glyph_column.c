// compiler/glyph_column.c | CHARMAP's separately compiled layout helper.
// Slots 0 through 39 occupy alternate columns. See README.md.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

int glyph_column(unsigned slot) {
    return slot * 2 + 1;
}
