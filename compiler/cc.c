// Ordinary host entry for the production compiler.
// Stage 0 and Q35 retain a host-preprocessed compatibility stream.
// Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
#ifdef CC_NAMED_SOURCE
#define source_header framed_header
#define location framed_location
#define write_log_byte host_write_log_byte
#endif
#include "parts/streams.inc"
#ifdef CC_NAMED_SOURCE
#undef source_header
static unsigned source_header(unsigned at, unsigned size, unsigned mark);
static void named_location(unsigned at);
#endif
#include "parts/tokens.inc"
#include "parts/headers.inc"
#include "parts/preprocessor.inc"
#ifdef CC_NAMED_SOURCE
#undef location
static void location(void) { named_location(bad); }
#endif
#include "parts/names.inc"
#include "parts/integers.inc"
#include "parts/nodes.inc"
#include "parts/records.inc"
#include "parts/enums.inc"
#include "parts/locals.inc"
#include "parts/storage.inc"
#include "parts/parameters.inc"
#include "parts/statements.inc"
#include "parts/parser.inc"
#include "parts/amd64.inc"
#include "parts/functions.inc"
#include "parts/translate.inc"
#ifdef CC_NAMED_SOURCE
#undef write_log_byte
#endif
