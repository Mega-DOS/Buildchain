// experiments/ld/test_limits.c | Exercise ADDR64 edges outside the Stage 0 VA range.
// See README.md. This is a host fixture, never part of the guest image.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
#include <assert.h>
#include "ld.c"

struct transfer raw(uint64_t op, uint32_t handle, uint64_t bytes, uint64_t count) {
    (void)op; (void)handle; (void)bytes; (void)count;
    assert(false);
    return (struct transfer){INVALID, 0, 0};
}

int main(void) {
    uint64_t result;
    uint64_t half = UINT64_C(1) << 63;
    assert(addr64(half, INT64_MAX, &result) && result == UINT64_MAX);
    assert(!addr64(half+1, INT64_MAX, &result));
    assert(addr64(half, half, &result) && !result);
    assert(!addr64(half-1, half, &result));
    assert(addr64(UINT64_MAX, 0, &result) && result == UINT64_MAX);
}
