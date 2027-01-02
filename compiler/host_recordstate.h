/* Hosted static-object row adapter for production CC.
 * Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
 */
#if !defined(CC_HOST_OBJECTS)
#error bounded hosted object capacity must be defined
#endif
static uint64_t records[16 * 5 + 64 * 3 + 64 + CC_HOST_OBJECTS * 4];
static unsigned tags;
static unsigned fields;
static unsigned constants;
static unsigned object_capacity = CC_HOST_OBJECTS;
