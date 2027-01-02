/* Full compiler composition. Linux supplies the first capacity adapter;
 * CC_FULL_GUEST deliberately remains a named future seam for #43/#44.
 * Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
 */
#include "full/preamble.inc"
#if defined(CC_HOSTED)
#include "host_limits.h"
#include "host_state.h"
#elif defined(CC_FULL_GUEST)
#error full guest capacity adapter is not implemented; see Buildchain #43 and #44
#else
#error full profile requires an explicit hosted or guest capacity adapter
#endif
#include "full/streamhead.inc"
#if defined(CC_HOSTED)
#include "host_put.h"
#endif
#include "full/streams.inc"
#include "full/tokens.inc"
#include "parts/headers.inc"
#include "parts/names.inc"
#include "parts/integers.inc"
#include "full/nodes.inc"
#if defined(CC_HOSTED)
#include "host_recordstate.h"
#endif
#include "full/records.inc"
#include "parts/enums.inc"
#include "full/locals.inc"
#include "full/storage.inc"
#include "parts/parameters.inc"
#include "full/statements.inc"
#include "full/parser.inc"
#include "full/amd64.inc"
#include "full/functions.inc"
#include "parts/translate.inc"
