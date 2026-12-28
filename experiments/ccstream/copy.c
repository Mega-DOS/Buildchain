// experiments/ccstream/copy.c | Copy raw bytes using only the granted streams.
// See README.md for the one-byte calls and their status codes.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

long have_input(void);
long have_output(void);
long read_byte(void);
long write_byte(long byte);
void diagnose(const char *message);

long transform(long byte) {
    return byte;
}

long stream_main(void) {
    if (have_input() < 1) {
        diagnose("copy needs input\r\n");
        return 1;
    }
    if (have_output() < 1) {
        diagnose("copy needs output\r\n");
        return 1;
    }

    long byte = read_byte();
    long status = 0;
    while (-1 < byte) {
        status = write_byte(transform(byte));
        if (1 < status) {
            diagnose("copy output full\r\n");
            return 2;
        }
        if (status) {
            diagnose("copy write failed\r\n");
            return 2;
        }
        byte = read_byte();
    }
    if (byte < -1) {
        diagnose("copy read failed\r\n");
        return 2;
    }
    return 0;
}
