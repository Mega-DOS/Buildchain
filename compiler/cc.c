// Ordinary host entry for the production compiler.
// Stage 0 and Q35 retain the exact joined stream through source_parts.py.
// Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
#ifdef CC_HOSTED
#include "profile_full.h"
#else
#ifdef CC_FULL_GUEST
#include "profile_full.h"
#else
#include "profile_base.h"
#endif
#endif
