
static void enum_definition(unsigned tag) {
    if (find_tag(tag) != 16) fail(tag, "duplicate tag");
    if (tags == 16) fail(tag, "tag limit");
    if (error) return;
    unsigned row = tags * 5;
    records[row] = tag;
    records[row+1] = constants;
    records[row+3] = 4;
    records[row+4] = 4;
    tags += 1;
    need('{');
    bool more = true;
    while (more && !error) {
        unsigned at = name();
        if (error) return;
        if (enumerator(at) || lookup(at) || alias_type(at) || object_slot(at))
            fail(at, "enumerator conflict");
        if (constants == 64) fail(at, "enumerator limit");
        if (error) return;
        unsigned value = constants - records[row+1];
