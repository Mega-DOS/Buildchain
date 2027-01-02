
// Structures and enums share one tag namespace and one wide array.
// Each tag row holds name, first member, end, size and alignment.
// Struct ranges are word offsets starting at 80 (name, offset, type).
// Enum ranges index 64 words at 272. Sixteen four-word object rows
// follow at 336. All ranges are half-open. Names borrow the input.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
#define STORAGE 786432
static uint64_t records[16 * 5 + 64 * 3 + 64 + 16 * 4];
static unsigned tags;
static unsigned fields;
static unsigned constants;
static unsigned object_capacity;
