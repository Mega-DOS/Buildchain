/* Hosted translation backing adapter for production CC.
 * Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
 */
#if !defined(CC_HOST_LOG)
#error bounded hosted diagnostic capacity must be defined
#endif
#define diagnostics fixed_diagnostics
#include "full/state.inc"
#undef diagnostics
static uint8_t diagnostics[CC_HOST_LOG];
