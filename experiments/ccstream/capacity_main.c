// Run the same counted streams as the other host tests. Keep these readings
// outside the simulated log and the product. See README.md, Bootstrap replacement.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
#define main host_main
#include HOST_RUNTIME
#undef main

void report_capacity(void);

void capacity_field(const char *name, unsigned used, unsigned capacity) {
    fprintf(stderr, " %s=%u/%u", name, used, capacity);
}

int main(int argc, char **argv) {
    int result = host_main(argc, argv);
    if (!result) {
        fputs("capacity", stderr);
        report_capacity();
        fputc('\n', stderr);
    }
    return result;
}
