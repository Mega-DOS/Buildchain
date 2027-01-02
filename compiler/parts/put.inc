
static void put(unsigned c, bool log) {
    if (log) {
        if (logged == 4096) fail(length, "evidence limit");
        else {
            diagnostics[logged] = c;
            logged += 1;
        }
    } else if (!error) {
        if (used >= OUTPUT) fail(length, "assembly limit");
        else if (!fits(length, used + 1)) fail(length, "workspace full");
        else {
            workspace[SPACE - 1 - used] = c;
            used += 1;
        }
    }
}
