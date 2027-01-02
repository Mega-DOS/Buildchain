/* Bounded Linux capacity adapter for the production compiler.
 * Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
 */
#ifndef CC_HOST_SPACE
#error CC_HOST_SPACE must be defined
#endif
#ifndef CC_HOST_OUTPUT
#error CC_HOST_OUTPUT must be defined
#endif
#ifndef CC_HOST_LOG
#error CC_HOST_LOG must be defined
#endif
#ifndef CC_HOST_FUNCTIONS
#error CC_HOST_FUNCTIONS must be defined
#endif
#ifndef CC_HOST_NODES
#error CC_HOST_NODES must be defined
#endif
#ifndef CC_HOST_DEPTH
#error CC_HOST_DEPTH must be defined
#endif
#ifndef CC_HOST_STORAGE
#error CC_HOST_STORAGE must be defined
#endif
#define STORAGE CC_HOST_STORAGE

// Hosted capacities can exceed the 16-bit values of fixed enumerators.
#define SPACE CC_HOST_SPACE
#define OUTPUT CC_HOST_OUTPUT
#define LOG CC_HOST_LOG
#define NODES CC_HOST_NODES
#define FUNCTIONS CC_HOST_FUNCTIONS
#define DEPTH CC_HOST_DEPTH
