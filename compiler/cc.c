// Ordinary host entry for the production compiler.
// Stage 0 and Q35 retain the exact joined stream through source_parts.py.
// Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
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
#include "parts/tokens.inc"
#include "parts/headers.inc"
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
