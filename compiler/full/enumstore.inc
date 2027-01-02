
// Complete one fixed enumeration row after the full enum parser accepts it.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
static void store_enumerator(unsigned index, unsigned at, unsigned value) {
    records[272+index] = at + value * 65536;
}
