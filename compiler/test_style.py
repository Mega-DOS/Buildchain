"""AMD64 clear calls against the public Core TUI. See README.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import subprocess

import test_compiler as tests
import headers as h
import style


# Observe the actual boundary, then forward to the unmodified implementation.
# A different descriptor pointing at the same cells must fail too.
DRIVER = b"""#include <md/executive/tui.h>
#include <stdlib.h>
long program_main(void);
long clear_grid(struct tui_screen *);
bool __real_tui_init(struct tui_screen *, int, int, struct tui_cell *, size_t);
void __real_tui_clear(struct tui_screen *, struct tui_style);
static struct tui_screen *screen;
static struct tui_cell *grid;
static int clears;
bool __wrap_tui_init(struct tui_screen *s, int x, int y, struct tui_cell *p, size_t n) {
    if (screen || x != 80 || y != 25 || n != 2000) exit(10);
    screen = s;
    grid = p;
    return __real_tui_init(s, x, y, p, n);
}
void __wrap_tui_clear(struct tui_screen *s, struct tui_style style) {
    if (!s || s != screen || s->cells != grid) exit(11);
    unsigned ink = clears ? 0x123456 : 0xaabbcc;
    unsigned paper = clears ? 0xabcdef : 0x101020;
    if (style.ink != ink || style.paper != paper) exit(12);
    __real_tui_clear(s, style);
    if (s->cursor_visible || s->cells != grid) exit(13);
    for (int i = 0; i < 2000; ++i)
        if (grid[i].scalar != ' ' || grid[i].style.ink != ink || grid[i].style.paper != paper)
            exit(14);
    ++clears;
}
int main(void) {
    if (program_main() != 73 || clears != 1) return 15;
    struct tui_screen other;
    struct tui_cell cells[2000];
    if (!__real_tui_init(&other, 80, 25, cells, 2000)) return 16;
    screen = &other;
    grid = cells;
    if ((uintptr_t)screen <= UINT32_MAX) return 18;
    tui_cursor(screen, 7, 2);
    if (clear_grid(screen) != 73 || clears != 2) return 17;
    return 0;
}
"""


def main(core):
    c = tests.Compiler()
    c.setUpClass()
    root = c.work
    original, entries = h.public_files(core)
    failures = [*h.public_inputs(core), *style.refusals(entries)]
    for name, data, expected in failures:
        c.assertEqual(c.invoke("bootstrap", data, 32768, 4096, 1), (b"", expected))
        print(name, expected)

    def build(label, src):
        data = h.bundle(src, entries)
        asm, log = c.invoke("bootstrap", data, 32768)
        obj, _ = c.invoke("as", asm, 16384)
        style.check_caller(src, log, obj)
        print(label, len(data), len(asm), len(obj), sha256(obj).hexdigest(), log)
        (root / (label + ".c")).write_bytes(src)
        (root / (label + ".s")).write_bytes(b".bss\n.p2align 3\n" + asm)
        return data, asm, log, obj

    build("prefix", style.prefix(original))
    data, asm, log, obj = build("wrapper", style.WRAPPER)
    # Exercise the same link as the independent Q35 register check.
    (root / "unit.obj").write_bytes(obj)
    image = tests.reference_image(root, style.ENTRY)
    print("register witness", len(image), sha256(image).hexdigest())

    # Replay refusals in one address space, including a short write,
    # then retry with exactly the original output capacity.
    args = [root / "check-ir", "32768,4096", data]
    messages = log + b"exit 0\n"
    for _, bad, expected in failures:
        args.extend(["32768,4096", bad])
        messages += expected + b"exit 1\n"
    args.extend([f"{len(asm)-1},4096", data, f"{len(asm)},{len(log)}", data])
    messages += h.diagnostic(len(data), b"output full") + b"exit 1\n"
    seen = subprocess.run(args, capture_output=True, timeout=10, check=True)
    c.assertEqual(seen.stderr, messages + log + b"exit 0\n")
    c.assertEqual(seen.stdout, asm + asm[:-1] + asm)
    retry = root / "retry"
    retry.mkdir()
    (retry / "unit.obj").write_bytes(c.invoke("as", seen.stdout[-len(asm):], 16384)[0])
    c.assertEqual((retry / "unit.obj").read_bytes(), obj)
    c.assertEqual(tests.reference_image(retry, style.ENTRY), image)
    c.assertEqual((root / "unit.exe").read_bytes(), image)
    (root / "driver.c").write_bytes(DRIVER)
    cc = [tests.builder.seed.PORT.cpu.compiler()[0], "-std=c23", "-O2", "-mno-red-zone",
          "-I", core / "executive/include/public", "-I", core / "tui/include/private"]
    subprocess.run([*cc, "-c", core / "tui/lib/tui.c", core / "tui/lib/field.c", "driver.c"],
                   cwd=root, check=True)

    def execute(prefix, wrapper, expected):
        flags = cc if prefix.endswith(".c") else cc[:1]
        subprocess.run([*flags, prefix, wrapper, "driver.o", "tui.o", "field.o",
                        "-Wl,--wrap=tui_init,--wrap=tui_clear", "-o", "run"], cwd=root, check=True)
        c.assertEqual(subprocess.run([root / "run"]).returncode, expected)

    execute("prefix.c", "wrapper.c", 0)
    execute("prefix.s", "wrapper.s", 0)
    for before, after, status in ((b"movq %rax, %rdi", b"movl %eax, %edi", 11),
                                  (b"$1193046", b"$1193047", 12),
                                  (b"$11259375", b"$11259374", 12),
                                  (b" movq $73, %rax", b" movq $0, %rax", 17)):
        text = (root / "wrapper.s").read_bytes()
        c.assertEqual(text.count(before), 1)
        (root / "bad.s").write_bytes(text.replace(before, after))
        execute("prefix.s", "bad.s", status)
    execute("prefix.s", "wrapper.s", 0)
    print("Real TUI cleared both 2000-cell grids. Pointer, ink, paper and result faults rejected.")

    # Use a different tag and two full-width fields. A nested call
    # must preserve the final argument, including bit 63.
    src = (b"struct P {unsigned lo,hi;};void tick(void);void paint(int,struct P);"
           b"static int count(void){return 0x7fffffffu < -1;}"
           b"long program_main(void){tick();paint(count(),(struct P){0xffffffffU,0X80000001});"
           b"tick();return 73;}")
    asm, _ = c.invoke("bootstrap", src, 32768)
    c.invoke("as", asm, 16384)
    (root / "pair.s").write_bytes(asm)
    (root / "pair.c").write_bytes(src)
    (root / "observe.c").write_bytes(b"""
        #include <stdlib.h>
        struct P {unsigned lo,hi;};
        static int calls;
        void tick(void) {
            if (calls != 0 && calls != 2) exit(2);
            ++calls;
        }
        void paint(int n, struct P p) {
            if (calls != 1 || n != 1 || p.lo != 0xffffffff || p.hi != 0x80000001) exit(2);
            ++calls;
        }
        long program_main(void);
        int main(void){return program_main() != 73 || calls != 3;}
    """)
    for unit in ("pair.s", "pair.c"):
        subprocess.run([*cc, "observe.c", unit, "-o", "pair"], cwd=root, check=True)
        subprocess.run([root / "pair"], check=True)
    print("Full-width pair, nested unsigned comparison and repeated void calls passed.")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--core", type=Path, required=True)
    main(parser.parse_args().core.resolve())
