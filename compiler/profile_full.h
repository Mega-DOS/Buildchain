/* Full compiler composition. Linux and Mega-DOS select bounded adapters.
 * Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
 */
#ifdef CC_NAMED_SOURCE
#define source_header framed_header
#define location framed_location
#define write_log_byte host_write_log_byte
#endif
#include "full/preamble.inc"
#ifdef CC_HOSTED
#define CC_BOUNDED_PROFILE
#include "host_limits.h"
#include "host_state.h"
#else
#ifdef CC_FULL_GUEST
#define CC_BOUNDED_PROFILE
#include "guest_limits.h"
/* Reuse the large state owner without enabling hosted-only entry modes. */
#define CC_HOSTED
#include "host_state.h"
#undef CC_HOSTED
#else
#error full profile requires an explicit hosted or guest capacity adapter
#endif
#endif
#include "full/streamhead.inc"
#ifdef CC_BOUNDED_PROFILE
#include "host_put.h"
#endif
#include "full/streams.inc"
#ifdef CC_NAMED_SOURCE
#undef source_header
static unsigned source_header(unsigned at, unsigned size, unsigned mark);
static void named_location(unsigned at);
#endif
#include "full/tokens.inc"
#include "host_headers.h"
#include "full/headers.inc"
#include "host_preprocessor.h"
#include "full/preprocessor.inc"
#ifdef CC_NAMED_SOURCE
#undef location
static void location(void) { named_location(bad); }
#endif
#include "full/names.inc"
#include "parts/integers.inc"
#include "full/nodes.inc"
#ifdef CC_BOUNDED_PROFILE
#include "host_recordstate.h"
#endif
#include "full/records.inc"
#include "host_enum.h"
#include "host_enumstore.h"
#include "full/enums.inc"
#include "full/locals.inc"
#include "full/storage.inc"
#include "full/parameters.inc"
#include "full/statements.inc"
#include "full/parser.inc"
#include "full/amd64.inc"
#include "full/functions.inc"
#include "full/translate.inc"
#ifdef CC_NAMED_SOURCE
#undef write_log_byte
#endif
#undef CC_BOUNDED_PROFILE
