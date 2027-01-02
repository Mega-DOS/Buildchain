/* Hosted diagnostic and assembly capacity adapter for production CC.
 * Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
 */
static void put(unsigned c, bool log) {
    if (log) {
        if (logged == CC_HOST_LOG) fail(length, "evidence limit");
        else {
            diagnostics[logged] = c;
            logged += 1;
        }
    } else if (!error) {
        if (used >= OUTPUT) fail(length, "assembly limit");
        else if (!fits(length, used + 1)) fail(length, "workspace full");
        else {
            workspace[length+used] = c;
            used += 1;
        }
    }
}
