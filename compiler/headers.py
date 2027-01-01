"""compiler/headers.py | Original bytes and independent header expectations.

These fixtures supply named inputs on the one existing stream. Only CC
opens them by name. See README.md. Mega-DOS contributors and OpenAI Codex.
"""
from hashlib import sha256
from pathlib import Path

import ordinary

HERE = Path(__file__).resolve().parent
MAIN = (b"static long column(long n) { return n * 2 + 1; }\r\n"
        b' /* comment */ # include "grid/row.h" // resume here\r\n'
        b"#include <grid/row.h>\n"
        b"long program_main(void) {\n"
        b"    octet y = 258;\n"
        b"    return row(y) + column(3);\n"
        b"}\n")
ROW = (b"#pragma once\n#include <types.h>\r"
       b"static offset row(octet y) { return y * 80; }")
TYPES = b"typedef unsigned char octet;\ntypedef long offset; // no final LF"
INPUTS = [(b"types.h", TYPES), (b"grid/row.h", ROW)]
GRAPH = {b"column": [], b"row": [], b"program_main": [b"row", b"column"]}
ANSWER = 2 * 80 + 7  # 258 reduced to an unsigned byte, then column 2*3+1.
SIMPLE = b"long program_main(void){return 17;}"
INCLUDE = b'#include "a"\n'

# Independent review witness. C joins the first two physical lines
# before removing comments, so the first /* is inside the // comment.
# Without that join CC used to compile the second definition instead.
RESULT = [(b"types.h", b"typedef long result;\n")]
CHOICES = (b"result program_main(void){return 7;}\n/*/\n"
           b"result program_main(void){return 8;}\n// */\n")
CONTINUED = b'#include "types.h" // \\\n/*\n' + CHOICES
CORRECTED = b'#include "types.h" // /*\n' + CHOICES


def bundle(main, entries):
    return main + b"\x1eH\n" + b"".join(key + b"\n" + data + b"\x1e" for key, data in entries)


def diagnostic(at, why, path=b""):
    prefix = b"header " + path + b" " if path else b""
    return prefix + b"byte %d - %s\r\n" % (at, why)


def ordinary_caller():
    # The later call site must count the original comment and CRLF.
    source = (ordinary.REQUEST + b"/*" + b"x"*8192 + b"*/\r\n#include <decl.h>\r\n"
              + ordinary.CALLER.split(b"\n", 1)[1])
    return bundle(source, [(b"decl.h", b"typedef long value; value helper(value);")])


def splice_refusals():
    reason = b"unsupported line splice"
    yield "continued", bundle(CONTINUED, RESULT), diagnostic(22, reason)
    for ending, nl in (("lf", b"\n"), ("crlf", b"\r\n"), ("cr", b"\r")):
        splice = b"\\" + nl
        definition = b"T program_main(void){return 8;}" + nl
        alias = b"typedef long T;" + nl
        main = b'#include "h" // ' + splice + alias + definition
        yield "include-" + ending, bundle(main, [(b"h", nl)]), diagnostic(16, reason)
        header = b"#pragma once // " + splice + alias
        yield "once-" + ending, bundle(b'#include "h"\n' + definition, [(b"h", header)]), diagnostic(
            16, reason, b"h")

        # Include a prior line ending in each offset. The raw source and
        # the nested file must both report the original backslash.
        for name, prefix, suffix in (
                ("line", b"// note ", nl + SIMPLE),
                ("block", b"/* note ", b"*/" + SIMPLE),
                ("token", b"long program_ma", b"in(void){return 7;}"),
                ("directive", b"#incl", b'ude "b"' + nl + SIMPLE)):
            before = b"// first" + nl + prefix
            data = before + splice + suffix
            tag = name + "-" + ending
            yield tag, data, diagnostic(len(before), reason)
            nested = [(b"a", b'#include "inner"\n'), (b"inner", data)]
            yield "nested-" + tag, bundle(INCLUDE, nested), diagnostic(len(before), reason, b"inner")
        role = b"#pragma megados role " + splice + b"program" + nl + SIMPLE
        yield "role-" + ending, role, diagnostic(role.index(b"\\"), reason)

    # Only main EOF matters here, even as the unused record grows.
    for n in (0, 10, 1000):
        data = bundle(b'#include "h"\n', [(b"h", b"typedef long T;"), (b"unused", b" "*n)])
        yield f"entry-{n}", data, diagnostic(13, b"missing entry")


def refusals():
    yield "missing", bundle(MAIN, []), diagnostic(MAIN.index(b"#"), b"missing header")
    yield "nested", bundle(MAIN, INPUTS[1:]), diagnostic(
        ROW.index(b"#include"), b"missing header", b"grid/row.h")
    bad = ROW.replace(b">", b'"')
    yield "delimiter", bundle(MAIN, [(b"grid/row.h", bad)]), diagnostic(
        bad.index(b'"'), b"expected header delimiter", b"grid/row.h")
    broken = MAIN.replace(b"column(3)", b"lost(3)")
    yield "resume", bundle(broken, INPUTS), diagnostic(broken.index(b"lost"), b"unknown name")
    broken = ROW.replace(b"y * 80", b"missing * 80")
    yield "nested-resume", bundle(MAIN, [INPUTS[0], (b"grid/row.h", broken)]), diagnostic(
        broken.index(b"missing"), b"unknown name", b"grid/row.h")
    yield "cycle", bundle(INCLUDE + SIMPLE, [(b"a", INCLUDE)]), diagnostic(0, b"recursive include", b"a")
    yield "unclosed", bundle(INCLUDE + SIMPLE, [(b"a", b"/*"), (b"b", b"*/")]), diagnostic(
        0, b"unterminated comment", b"a")
    yield "visits", bundle(INCLUDE*33 + SIMPLE, [(b"a", b"")]), diagnostic(
        len(INCLUDE)*32, b"include limit")
    entries = [(bytes([n]), b"") for n in range(97, 106)]
    yield "count", bundle(SIMPLE, entries), diagnostic(len(bundle(SIMPLE, entries[:8])), b"header limit")
    tail = bundle(SIMPLE, [(b"a", b"typedef int t;")])[:-1]
    yield "truncated", tail, diagnostic(len(tail), b"incomplete header")


def public_files(core):
    """Keep the exact public file. Only these two scalar excerpts are fixtures."""
    main = (HERE / "charmap.c").read_bytes()
    path = b"md/executive/tui.h"
    public = (core / "executive/include/public" / path.decode()).read_bytes()
    if (sha256(main).hexdigest() != "f8ebdc2c2c92a558dbecfb1bc890c15d0ccbb52d2176bfabb7a6015d2bf3ce6b"
            or sha256(public).hexdigest() != "0bae2b6764b081581a0016527bfffe77da72ad0ded54475194b7fd4bbaef1f42"):
        raise ValueError("Recheck CHARMAP and public header positions")
    entries = [(path, public), (b"stddef.h", b"typedef unsigned long size_t;\n"),
               (b"stdint.h", b"typedef int int32_t;\ntypedef unsigned int uint32_t;\n")]
    return main, entries


def public_inputs(core):
    main, entries = public_files(core)
    path = entries[0][0]
    for n, name, at in ((1, "stddef", 300), (2, "stdint", 320)):
        yield name, bundle(main, entries[:n]), diagnostic(at, b"missing header", path)
    # All declarations consumed. Resume in unchanged CHARMAP at its
    # first file-scope storage declaration, after the helper prototype.
    yield "storage", bundle(main, entries), diagnostic(275, b"expected type")
