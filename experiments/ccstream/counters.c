// Host-only access to the actual counters after one complete translation.
// Keep the tool in its own translation unit. The replacement typedefs can
// conflict with the host C library. See README.md, Bootstrap replacement.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
#include TOOL_SOURCE

void capacity_field(const char *name, unsigned used, unsigned capacity);

void report_capacity(void) {
#if defined(COUNT_CC)
    static_assert(SPACE == 496 * 1024);
#define SLOTS(a) (sizeof (a) / sizeof (a)[0])
    capacity_field("functions", nfunc, SLOTS(funcs));
    capacity_field("constants", nconstant, SLOTS(constants));
    capacity_field("fields", nfield, SLOTS(fields));
    capacity_field("fields2", nfield2, SLOTS(fields2));
#if defined(REPLACEMENT)
    capacity_field("byte_objects", nbyte_object, SLOTS(byte_names));
    capacity_field("wide_objects", nwide_object, SLOTS(wide_names));
    capacity_field("globals", nglobal_object, SLOTS(global_names));
#else
    capacity_field("byte_objects", nbyte_object, SLOTS(byte_objects));
    capacity_field("wide_objects", nwide_object, SLOTS(wide_objects));
    capacity_field("globals", nglobal_object, SLOTS(global_objects));
#endif
#elif defined(COUNT_AS)
    static_assert(SOURCE_SPACE == 448 * 1024 && OBJECT_SPACE == 128 * 1024);
    static_assert(BSS_LIMIT == 768 * 1024);
    capacity_field("symbols", symbol_count, SYMBOLS);
    capacity_field("fixups", fixup_count, FIXUPS);
#elif defined(COUNT_LD)
    static_assert(LIMIT == 128 * 1024 && sizeof image == 132 * 1024);
    unsigned sites = 0;
    for (unsigned i = CODE; i <= ABI; ++i) sites += sections[i].count;
    capacity_field("coff", u32(12), SYMBOLS);
    capacity_field("relocations", sites, SITES);
    capacity_field("bss", sections[ZERO].size, BSS_LIMIT);
#else
#error Select one Stage 0 tool
#endif
}
