// Ordinary host entry for the production compiler.
// Stage 0 and Q35 retain the exact joined stream through source_parts.py.
// Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
#ifdef CC_NAMED_SOURCE
#define source_header framed_header
#endif
#include "parts/streams.inc"
#ifdef CC_NAMED_SOURCE
#undef source_header
static unsigned source_header(unsigned at, unsigned size, unsigned mark);
#endif
#include "parts/tokens.inc"
#include "parts/headers.inc"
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
