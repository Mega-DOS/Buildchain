#pragma megados role program
// FILTER caller. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
long have_input(void);
long have_output(void);
long read_byte(void);
long write_byte(long byte);
unsigned char transform(unsigned char byte);

long stream_main(void) {
    if (have_input() < 1) return 1;
    if (have_output() < 1) return 1;
    unsigned char pair[2];
    long byte = read_byte();
    while (-1 < byte) {
        pair[0] = byte;
        pair[1] = transform(pair[0]);
        if (write_byte(pair[1])) return 2;
        byte = read_byte();
    }
    return byte < -1 ? 2 : 0;
}
