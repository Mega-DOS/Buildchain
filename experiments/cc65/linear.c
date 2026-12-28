long scale(long x) {
    return x * 3 + 6;
}
long program_main(void) {
    long i = 0;
    long total = 2;
    while (i < 3) {
        total = total + scale(i);
        i = i + 1;
    }
    return total;
}
