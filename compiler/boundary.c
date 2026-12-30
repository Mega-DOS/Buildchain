// compiler/boundary.c | Bit 63 decides whether both narrowings run.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
static unsigned long high(void) { return 2147483648; }
static int payload(void) { return 66047; }
static long receive(unsigned short x) { return x; }
static unsigned char narrow(int x) { return x; }
long program_main(void) {
    return high() * (4294967295 + 1) ? receive(payload()) * 1000 + narrow(payload()) : 2;
}
