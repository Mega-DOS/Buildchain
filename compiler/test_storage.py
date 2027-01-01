"""Focused host test of static storage against Core. See README.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from runpy import run_path
import subprocess

import test_compiler as tests
import headers as h
import storage as s

DRIVER = b"""#include <md/executive/tui.h>
#include <assert.h>
long program_main(void);
long short_grid(void);
static struct tui_screen *saved;
long observe(struct tui_screen *s, struct tui_cell *p) {
    assert((uintptr_t)s % alignof(struct tui_screen) == 0);
    assert((uintptr_t)p % alignof(struct tui_cell) == 0);
    assert(s->cells == p && s->columns == 80 && s->rows == 25);
    if (!saved) {
        for (int i=0; i<2000; ++i)
            assert(!p[i].scalar && !p[i].style.ink && !p[i].style.paper);
        saved = s;
        p[1999].scalar = 72;
        return 1;
    }
    assert(s == saved && p[1999].scalar == 72);
    return 2;
}
int main(void) {
    assert(program_main() == 1);
    assert(short_grid() == -1);
    assert(saved->cells[1999].scalar == 72);
    assert(program_main() == 2);
}
"""


def main(core):
    c = tests.Compiler()
    c.setUpClass()
    root = c.work
    check_frames = run_path(str(core / "test/assembly_frames.py"))["check_frames"]
    cc = [tests.builder.seed.PORT.cpu.compiler()[0], "-std=c23", "-O2", "-mno-red-zone",
          "-I", core / "executive/include/public", "-I", core / "tui/include/private"]
    caller, entries = s.caller(core)
    # These two units intentionally use the same static names. One
    # cell too few must take the guarded return before calling observe.
    short = caller.replace(b"program_main", b"short_grid").replace(b"cells, 2000", b"cells, 1999")
    short_asm, _ = c.invoke("bootstrap", h.bundle(short, entries), 32768)
    c.invoke("as", short_asm, 16384)
    (root / "short.c").write_bytes(short)
    (root / "short.s").write_bytes(b".bss\n.p2align 3\n" + short_asm)
    for name, data, expected in h.public_inputs(core):
        c.assertEqual(c.invoke("bootstrap", data, 32768, 4096, 1), (b"", expected))
        print(name, expected)
    for real, source in ((False, s.PROGRAM), (True, caller)):
        stream = h.bundle(source, entries)
        asm, log = c.invoke("bootstrap", stream, 32768)
        obj, _ = c.invoke("as", asm, 16384)
        print("caller" if real else "standalone", len(stream), len(asm), len(log), len(obj),
              sha256(obj).hexdigest(), log)
        # Give ELF the same eight-byte BSS base alignment as native COFF.
        (root / "unit.s").write_bytes(b".bss\n.p2align 3\n" + asm)
        if real:
            s.check_object(obj, True)
            c.assertIn(b" call tui_init\n", asm)
            (root / "driver.c").write_bytes(DRIVER)
            providers = [core / "tui/lib/tui.c", core / "tui/lib/field.c"]
        else:
            c.check_header_retry(stream, s.refusals())
            image = c.image(asm)
            s.check_image(image, obj)
            # Matched wrong reads and writes still return 421725. Rebuild
            # both products and require each to expose the bad displacement.
            for old, new, count, why in (
                    (b"$23988, %rax", b"$23976, %rax", 2, "grid offset"),
                    (b"$12, %rcx", b"$8, %rcx", 3, "rows offset")):
                c.assertEqual(asm.count(old), count)
                bad = asm.replace(old, new)
                changed = c.invoke("as", bad, 16384)[0]
                linked = c.image(bad)
                for exe, unit in ((linked, changed), (image, changed), (linked, obj)):
                    with c.assertRaisesRegex(ValueError, why):
                        s.check_image(exe, unit)
                print("rejected", why, "in COFF and PE")
            retry, _ = c.invoke("bootstrap", stream, 32768)
            c.assertEqual((retry, c.image(retry)), (asm, image))
            s.check_image(image, obj)
            c.assertEqual(check_frames(asm, s.GRAPH), 128)
            c.assertIn(b"peak_nodes=31\r\n", log)
            print("image", len(image), sha256(image).hexdigest(), "stack", check_frames(asm, s.GRAPH))
            (root / "driver.c").write_text("long program_main(void);\n"
                                           f"int main(void){{return program_main() != {s.ANSWER};}}\n")
            providers = []
        (root / "reference.c").write_bytes(source)
        for unit in ("unit.s", "reference.c"):
            extra = [root / ("short.s" if unit == "unit.s" else "short.c")] if real else []
            subprocess.run([*cc, root / "driver.c", root / unit, *extra, *providers,
                            "-o", root / "run"], check=True)
            subprocess.run([root / "run"], check=True)
            print(unit, "passed", "real tui_init 2000, 1999, 2000" if real else s.ANSWER)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--core", type=Path, required=True)
    main(parser.parse_args().core.resolve())
