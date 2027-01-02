/* Bounded Linux capacity adapter for the production compiler.
 * Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
 */
#if (!defined(CC_HOST_SPACE) || !defined(CC_HOST_OUTPUT) || !defined(CC_HOST_LOG) || \
     !defined(CC_HOST_FUNCTIONS) || !defined(CC_HOST_NODES) || !defined(CC_HOST_DEPTH))
#error all bounded hosted compiler capacities must be defined
#endif

enum {
    SPACE = CC_HOST_SPACE,
    OUTPUT = CC_HOST_OUTPUT,
    LOG = CC_HOST_LOG,
    NODES = CC_HOST_NODES,
    FUNCTIONS = CC_HOST_FUNCTIONS,
    DEPTH = CC_HOST_DEPTH,
};
