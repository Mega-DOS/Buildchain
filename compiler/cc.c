// Ordinary host entry for the production compiler.
// Stage 0 and Q35 retain a host-preprocessed compatibility stream.
// Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
#ifdef CC_NAMED_SOURCE
#define source_header framed_header
#define location framed_location
#define write_log_byte host_write_log_byte
#endif
#include "parts/preamble.inc"
#ifdef CC_HOSTED
#include "host_limits.h"
#include "host_state.h"
#else
#include "parts/limits.inc"
#include "parts/state.inc"
#endif
#include "parts/streamhead.inc"
#ifdef CC_HOSTED
#include "host_put.h"
#else
#include "parts/put.inc"
#endif
#include "parts/streams.inc"
#ifdef CC_NAMED_SOURCE
#undef source_header
static unsigned source_header(unsigned at, unsigned size, unsigned mark);
static void named_location(unsigned at);
#endif
#include "parts/tokens.inc"
#ifdef CC_HOSTED
#include "host_headers.h"
#else
#include "parts/headerfixed.inc"
#endif
#include "parts/headers.inc"
#ifdef CC_HOSTED
#include "host_preprocessor.h"
#else
#include "parts/preprocessorfixed.inc"
#endif
#include "parts/preprocessor.inc"
#ifdef CC_NAMED_SOURCE
#undef location
static void location(void) { named_location(bad); }
#endif
#include "parts/names.inc"
#include "parts/integers.inc"
#include "parts/nodes.inc"
#include "parts/records.inc"
#ifdef CC_HOSTED
#include "host_enum.h"
#else
#include "parts/enumfixed.inc"
#endif
#include "parts/enumcommon.inc"
#ifdef CC_HOSTED
#include "host_enumstore.h"
#else
#include "parts/enumstore.inc"
#endif
#include "parts/enumtail.inc"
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
