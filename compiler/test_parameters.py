"""Focused AMD64 host test with a separate Core checkout. See README.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from runpy import run_path
import subprocess

import test_compiler as tests
import enums
import headers as h
import parameters as p

# Non-null arguments must reach the real implementation in the right
# registers. One cell too few must leave the first result usable.
DRIVER = b"""#include <md/executive/tui.h>
#include <assert.h>
bool open_grid(struct tui_screen *, struct tui_cell *);
bool short_grid(struct tui_screen *, struct tui_cell *);
int main(void) {
    struct tui_screen screen = {0};
    struct tui_cell cells[2000] = {0};
    assert(open_grid(&screen, cells));
    assert(screen.columns == 80 && screen.rows == 25 && screen.cells == cells);
    screen.cursor_x = 9;
    assert(!short_grid(&screen, cells));
    assert(screen.cursor_x == 9 && screen.cells == cells);
    assert(open_grid(&screen, cells) && screen.cursor_x == 0);
}
"""


def main(core):
    c = tests.Compiler()
    c.setUpClass()
    root = c.work
    entries = p.prefix(core)
    _, full = h.public_files(core)
    for name, stream, expected in h.public_inputs(core):
        actual = c.invoke("bootstrap", stream, 32768, 4096, 1)
        print(name, len(stream), actual)
        c.assertEqual(actual, (b"", expected))
    stream = h.bundle(p.PROGRAM, entries)
    c.check_header_retry(stream, p.refusals(entries))
    asm, log = c.invoke("bootstrap", stream, 32768)
    print("self-contained", len(stream), len(asm), len(log), len(c.image(asm)), log)
    # Use the running Core's checker even with the writer's test package
    # already imported by the bootstrap tools.
    frames = run_path(str(core / "test/assembly_frames.py"))["check_frames"]
    c.assertEqual(frames(asm, p.GRAPH), 192)
    c.assertIn(b"peak_nodes=21\r\n", log)
    (root / "program.s").write_bytes(asm)
    (root / "driver.c").write_bytes(DRIVER)
    files = []
    for name, n in (("open_grid", 2000), ("short_grid", 1999)):
        src = p.WRAPPER.replace(b"open_grid", name.encode()).replace(b"2000", str(n).encode())
        data = h.bundle(src, full)
        text, evidence = c.invoke("bootstrap", data, 32768)
        c.assertEqual(text, c.invoke("bootstrap", h.bundle(src, entries), 32768)[0])
        obj, _ = c.invoke("as", text, 16384)
        if n == 2000:
            p.check_wrapper(text, obj)
        print(name, len(data), len(text), len(evidence), len(obj), sha256(text).hexdigest(), evidence)
        c.assertEqual(text.count(b".extern "), 1)
        c.assertIn(b".extern tui_init\n", text)
        c.assertIn(b" call tui_init\n", text)
        files.append(root / (name + ".s"))
        files[-1].write_bytes(text)
    cc = [tests.builder.seed.PORT.cpu.compiler()[0], "-std=c23", "-O2", "-mno-red-zone"]
    subprocess.run([*cc, "-I", core / "executive/include/public", "-I", core / "tui/include/private",
                    root / "driver.c", *files, core / "tui/lib/tui.c", core / "tui/lib/field.c",
                    "-o", root / "run"], check=True)
    subprocess.run([root / "run"], check=True)
    print("real tui_init with 2000, 1999 and 2000 cells passed")
    (root / "entry.c").write_text("long program_main(void);\n"
                                  f"int main(void){{return program_main() != {p.ANSWER};}}\n")
    subprocess.run([*cc, root / "entry.c", root / "program.s", "-o", root / "program"], check=True)
    subprocess.run([root / "program"], check=True)
    print("self-contained return", p.ANSWER, "stack", frames(asm, p.GRAPH))

    # Compare the complete header with independent C23 layout, values
    # and calls. Only the reference compiler sees the system includes.
    stream = h.bundle(enums.PROGRAM, full)
    c.check_header_retry(stream, enums.refusals(full))
    asm, log = c.invoke("bootstrap", stream, 32768)
    stack = frames(asm, enums.GRAPH)
    c.assertEqual(stack, 160)
    c.assertIn(b"peak_nodes=37\r\n", log)
    print("enums", len(stream), len(asm), len(log), len(c.invoke("as", asm, 16384)[0]),
          len(c.image(asm)), "stack", stack, log)
    (root / "native.s").write_bytes(asm)
    (root / "reference.c").write_bytes(enums.PROGRAM)
    (root / "entry.c").write_text("long program_main(void);\n"
                                  f"int main(void){{return program_main() != {enums.ANSWER};}}\n")
    for source in ("native.s", "reference.c"):
        subprocess.run([*cc, "-I", core / "executive/include/public", root / "entry.c",
                        root / source, "-o", root / "program"], check=True)
        subprocess.run([root / "program"], check=True)
        print(source, "full header return", enums.ANSWER)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--core", type=Path, required=True)
    main(parser.parse_args().core.resolve())
