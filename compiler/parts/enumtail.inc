        constants += 1;
        more = take(',') && token != '}';
    }
    records[row+2] = constants;
    need('}');
    need(';');
}

// At file scope the tag may introduce a definition or a result type.
// 255 means the definition consumed the entire declaration.
static unsigned function_result(bool local) {
    bool external = !local && accept("extern");
    if (accept("void")) return NONE;
    if (!accept("enum")) return integer();
    unsigned at = name();
    if (!error && !local && !external && token == '{') {
        enum_definition(at);
        return 255;
    }
    return 128 + tag_index(at, true);
}
