// compiler/witness.c | The unselected unsigned arm changes the result.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
static long widen(unsigned x) { return 1 ? -1 : x; }
static long bump(long x) { return 1 + x; }
long program_main(void) { return 1 + bump(widen(0)); }
