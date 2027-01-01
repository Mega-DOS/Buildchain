"""compiler/test_charmap.py | Check CHARMAP against an installed Core TUI.

Run separately from the seed-only tests. See README.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import mkdtemp

from charmap_clear import check_witness
from charmap_link import check_direct
from charmap_storage import check_amd64

HERE = Path(__file__).resolve().parent
# Independently expected System V AMD64 integer-class arguments, in order.
CALLS = {
    "tui_init": ("zeroext i1", "ptr i32 i32 ptr i64"),
    "tui_clear": ("void", "ptr i64"),
    "glyph_column": ("i32", "i32"),
    "tui_label": ("zeroext i1", "ptr i64 i64 ptr i64 i64"),
    "tui_cursor": ("void", "ptr i32 i32"),
}


def check_arguments(flags, work, library):
    """Observe each client import in order, forwarding to the installed providers."""
    cc = flags[0]
    wraps = list(CALLS)
    wrap_flags = [f"-Wl,--wrap={name}" for name in wraps]
    redirect = []
    observer_flags = []
    if sys.platform == "darwin":
        # Darwin ld has no --wrap. Redirect these client imports in a
        # separate build of each caller, keeping its public declarations.
        wrap_flags = []
        redirect = [f"-D{name}=__wrap_{name}" for name in wraps]
        observer_flags = [f"-D__real_{name}={name}" for name in wraps]
    observer = work / "charmap_args.o"
    subprocess.run([*flags, *observer_flags, "-c", HERE / "charmap_args.c", "-o", observer],
                   check=True)
    helper = work / "glyph_column.o"

    def observe(name, expected, *, retry=False, probe=None, members=None):
        caller = "charmap" if probe or members else name
        abi = work / ("charmap_abi-retry.o" if retry else "charmap_abi.o")
        obj = work / (caller + ".o")
        if redirect:
            obj = work / (caller + "-redirect.o")
            if not obj.exists():
                subprocess.run([*flags, *redirect, "-c", work / (caller + ".c"), "-o", obj],
                               check=True)
        program = work / (name + ("-observed-retry" if retry else "-observed"))
        subprocess.run([cc, *wrap_flags, obj, helper, probe or observer, abi,
                        *(members or (library,)), "-o", program], check=True)
        result = subprocess.run([program])
        if result.returncode != expected:
            raise ValueError(f"{name}: expected observer status {expected}, got {result.returncode}")
        print(f"{name}: observer status {expected}")

    observe("charmap", 0)
    print("Verified init, clear on same grid (aabbcc/101020), column, label and cursor")
    print("Verified e2 94 8c, length 3, rect (7,2,1,1), style 101020/ffe280, cursor (7,2), 2000 cells")
    print("LP64 record copies passed, rect (-17,6,4,3), count 0x100000003, rendered cell and screen")
    source = (work / "charmap.c").read_text()
    clear = "tui_clear(&screen, (struct tui_style){0xaabbcc, 0x101020});"
    column = "int x = glyph_column(3);"
    # Change only private test copies. A four-byte count includes the literal's
    # terminating NUL, so even the overcount stays within the source object.
    for name, old, new, status, hidden in (
            ("count4", r'\x8c", 3', r'\x8c", 4', 11, True),
            ("count2", r'\x8c", 3', r'\x8c", 2', 11, False),
            ("glyph", r"\x8c", r"\x90", 12, False),
            ("wide", "{x, 2, 1, 1}", "{x, 2, 2, 1}", 13, True),
            ("tall", "{x, 2, 1, 1}", "{x, 2, 1, 2}", 13, True),
            ("column", "{x, 2, 1, 1}", "{6, 2, 1, 1}", 13, False),
            ("row", "{x, 2, 1, 1}", "{x, 3, 1, 1}", 13, False),
            ("ink", "{0x101020, 0xffe280}", "{0x101021, 0xffe280}", 14, False),
            ("paper", "{0x101020, 0xffe280}", "{0x101020, 0xffe281}", 14, False),
            ("cursor", "cursor(&screen, x, 2)", "cursor(&screen, x, 3)", 15, False),
            ("background", "0xaabbcc", "0xaabbcd", 27, True),
            ("clear-paper", "0xaabbcc, 0x101020", "0xaabbcc, 0x101021", 28, True),
            ("overwritten", clear, "tui_clear(&screen, (struct tui_style){0x123456, 0xabcdef});\n    "
             + clear, 27, True),
            ("extra-clear", clear, clear + "\n    " + clear, 25, True),
            ("clear-copy", clear, "struct tui_screen copy = screen;\n    " +
             clear.replace("&screen", "&copy"), 26, True),
            ("clear-grid", clear, "static struct tui_cell other[2000];\n    screen.cells = other;\n    "
             + clear + "\n    screen.cells = cells;\n    " + clear, 26, True),
            ("late-clear", clear + "\n    " + column, column + "\n    " + clear, 25, True),
            ("after-clear", clear, clear + "\n    cells[0].style.ink ^= 1;", 18, True)):
        if source.count(old) != 1:
            raise ValueError(f"{name}: expected a unique test edit")
        src = work / (name + ".c")
        obj = work / (name + ".o")
        src.write_text(source.replace(old, new))
        subprocess.run([*flags, "-c", src, "-o", obj], check=True)
        if hidden:
            # Require a real false positive from the old result-only check.
            direct = work / (name + "-direct")
            subprocess.run([cc, obj, helper, work / "check_charmap.o", library, "-o", direct],
                           check=True)
            subprocess.run([direct], check=True)
            print(f"{name}: ordinary result still passes")
        observe(name, status)

    # Keep the real application unchanged and vary only the extra call.
    source = (HERE / "charmap_args.c").read_text()
    for name, old, new, status in (
            ("copy-rect", "-17, 6, 4, 3", "-17, 6, 3, 4", 20),
            ("copy-text", "0x100000003ULL", "3", 21),
            ("copy-style", "cells[167].style,", "cells[166].style,", 22),
            ("copy-cell", "cells[167], snapshot", "cells[166], snapshot", 23),
            ("copy-screen", "snapshot = *screen;", "snapshot = *screen; snapshot.cursor_y = 7;", 24)):
        if source.count(old) != 1:
            raise ValueError(f"{name}: expected a unique probe edit")
        src = work / (name + ".c")
        obj = work / (name + ".o")
        src.write_text(source.replace(old, new))
        subprocess.run([*flags, *observer_flags, "-c", src, "-o", obj], check=True)
        observe(name, status, probe=obj)
    return observe


def check_clear_registers(amd64, work):
    """Check the two actual argument loads in Clang's freestanding AMD64 listing."""
    subprocess.run([*amd64, "-S", work / "overwritten.c", "-o", work / "overwritten.s"],
                   check=True)
    normal = (0xaabbcc, 0x101020)
    for name, styles in (("charmap", [normal]), ("overwritten", [(0x123456, 0xabcdef), normal])):
        lines = (work / (name + ".s")).read_text().splitlines()
        code = [" ".join(line.partition("#")[0].split()) for line in lines]
        code = [line for line in code if line]
        sites = [i for i, line in enumerate(code) if line == "callq tui_clear"]
        if len(sites) != len(styles):
            raise ValueError(f"{name}: unexpected clear calls {sites}")
        for site, (ink, paper) in zip(sites, styles):
            # One INTEGER eightbyte, little endian. Writing EDI zero-extends to RDI.
            word = ink | (paper << 32)
            loads = code[site - 2:site]
            if set(loads) != {"movl $screen, %edi", f"movabsq ${word}, %rsi"}:
                raise ValueError(f"{name}: unexpected AMD64 clear arguments {loads}")
            print(f"{name}: tui_clear RDI=&screen RSI={word:#018x}")


def refuse_header(flags, work, header, name, old, new, check, diagnostic):
    original = (work / "include" / header).read_text()
    if original.count(old) != 1:
        raise ValueError(f"{name}: expected a unique header edit")
    folder = work / name
    changed = folder / header
    changed.parent.mkdir(parents=True)
    changed.write_text(original.replace(old, new))
    trial = folder / (check + ".o")
    failed = subprocess.run([flags[0], "-I", folder, *flags[1:], "-c",
                             work / (check + ".c"), "-o", trial],
                            text=True, capture_output=True)
    (folder / "compile.log").write_text(failed.stderr)
    if (failed.returncode <= 0 or trial.exists() or
            "static assertion failed" not in failed.stderr or diagnostic not in failed.stderr):
        raise ValueError(f"{name}: expected layout refusal for {diagnostic}: {failed.stderr}")


def check_interface(flags, amd64, work, header):
    """Check the public declarations before building any client."""
    source = work / "charmap_interface.c"
    shutil.copyfile(HERE / source.name, source)
    for target, options in (("host", flags), ("amd64", amd64)):
        valid = [*options, "-fsyntax-only", source]
        subprocess.run(valid, check=True)
        for name, old, new, diagnostic in (
                ("focus", "TUI_LIST, TUI_MENU", "TUI_MENU, TUI_LIST", "TUI_LIST"),
                ("key", "TUI_F10, TUI_F11", "TUI_F11, TUI_F10", "TUI_F10"),
                ("result", "TUI_ACCEPT, TUI_CANCEL", "TUI_CANCEL, TUI_ACCEPT", "TUI_ACCEPT"),
                ("signed", "TUI_MENU, TUI_FIELD }", "TUI_MENU, TUI_FIELD, TUI_NEGATIVE = -1 }",
                 "tui_focus representation"),
                ("packed", "enum tui_key {", "enum __attribute__((packed)) tui_key {",
                 "tui_key representation"),
                ("labels", "const struct tui_text *labels", "struct tui_text *labels",
                 "tui_items.labels"),
                ("rows", "int32_t page_rows;", "uint32_t page_rows;", "tui_controls.page_rows"),
                ("order", "focus, previous;", "previous, focus;", "tui_controls.focus"),
                ("integer", "enum tui_key key;", "uint32_t key;", "tui_event.key"),
                ("text", "struct tui_text text;", "struct tui_items text;", "tui_event.text"),
                ("capacity", "char *scratch, size_t capacity", "char *scratch, long capacity",
                 "tui_open"),
                ("return", "enum tui_result tui_input", "uint32_t tui_input", "tui_input"),
                ("const", "tui_entry(struct tui_screen *, struct tui_rect, const",
                 "tui_entry(struct tui_screen *, struct tui_rect,", "tui_entry")):
            refuse_header(options, work, header, f"{target}-{name}", old, new,
                          "charmap_interface", ": " + diagnostic)
            print(f"{target}-{name}: refused {diagnostic}")
        subprocess.run(valid, check=True)
        print(f"{target}: installed TUI enums, layouts and prototypes passed again")


def check_layout(flags, work, header, program, before):
    """Reject altered private headers before linking or running incompatible calls."""
    # The first five keep both size and alignment. Packing just the style
    # keeps its size and offsets too. Use the existing LP64 assertions for
    # those six cases and the separate field type checks for the last two.
    for name, old, new, check, diagnostic in (
            ("text-order", "const char *bytes; size_t length;", "size_t length; const char *bytes;",
             "check_charmap", "offsetof(struct tui_text, bytes)"),
            ("style-order", "ink, paper", "paper, ink",
             "check_charmap", "offsetof(struct tui_style, ink)"),
            ("rect-order", "x, y, width, height", "x, y, height, width",
             "check_charmap", "offsetof(struct tui_rect, width)"),
            ("cell-order", "uint32_t scalar; struct tui_style style;",
             "struct tui_style style; uint32_t scalar;",
             "check_charmap", "offsetof(struct tui_cell, scalar)"),
            ("screen-order", "int32_t cursor_x, cursor_y;", "int32_t cursor_y, cursor_x;",
             "check_charmap", "offsetof(struct tui_screen, cursor_x)"),
            ("style-packed", "struct tui_style {", "struct __attribute__((packed)) tui_style {",
             "check_charmap", "alignof(struct tui_style)"),
            ("text-short", "const char *bytes; size_t length;", "const char *bytes; uint32_t length;",
             "charmap_abi", "tui_text.length"),
            ("rect-unsigned", "int32_t x, y, width, height", "uint32_t x, y, width, height",
             "charmap_abi", "tui_rect.x")):
        refuse_header(flags, work, header, name, old, new, check, diagnostic)
        if program.read_bytes() != before:
            raise ValueError(f"{name}: changed saved image")
        subprocess.run([program], check=True)
        print(f"{name}: refused {diagnostic}, saved CHARMAP unchanged and runnable")


def foreign_archive(core, work, cc):
    """Use Core's own two-member archive builder in a separate directory."""
    host = subprocess.check_output([cc, "-dumpmachine"], text=True).split("-")[0]
    other = "x86_64" if host in ("arm64", "aarch64") else "arm64"
    if sys.platform == "darwin":
        target = ["-arch", other]
    else:
        cpu = "aarch64" if other == "arm64" else other
        target = [f"--target={cpu}-unknown-linux-gnu", "-nostdlibinc"]
    folder = (work / "foreign").resolve()
    folder.mkdir()
    # Only the archive builder uses Core's private paths. Client compilation
    # still sees the isolated installed header and compiler builtins alone.
    build = ("import sys\nfrom pathlib import Path\nfrom tui.tools.build import archive\n"
             "archive(Path(sys.argv[1]), sys.argv[2:])")
    subprocess.run([sys.executable, "-B", "-c", build, folder, *target], cwd=core, check=True)
    return folder / "libmdtui.a"


def check(core, work):
    header = Path("md/executive/tui.h")
    include = work / "include"
    (include / header).parent.mkdir(parents=True)
    installed = core / ".build/include" / header
    if installed.read_bytes() != (core / "executive/include/public" / header).read_bytes():
        raise ValueError("Installed TUI header differs from its public source")
    shutil.copyfile(installed, include / header)
    library = core / ".build/libmdtui.a"
    cc = os.getenv("CLANG", "clang")
    builtins = subprocess.check_output([cc, "-print-resource-dir"], text=True).strip()
    flags = [cc, "-std=c23", "-Os", "-Wall", "-Wextra", "-Werror", "-ffreestanding",
             "-nostdinc", "-isystem", Path(builtins) / "include", "-I", include]
    amd64 = [*flags, "-target", "x86_64-unknown-none-elf", "-mno-red-zone", "-fno-stack-protector"]
    check_interface(flags, amd64, work, header)
    check_witness(flags, work)
    sources = ["charmap", "glyph_column", "check_charmap", "tui_second", "charmap_abi"]
    for name in sources:
        src = (core / "executive/test" if name == "tui_second" else HERE) / (name + ".c")
        local = work / src.name
        shutil.copyfile(src, local)
        subprocess.run([*flags, "-c", local, "-o", work / (name + ".o")], check=True)
        subprocess.run([*amd64, "-S", "-emit-llvm", local, "-o", work / (name + ".ll")], check=True)
    subprocess.run([*amd64, "-S", work / "charmap.c", "-o", work / "charmap.s"], check=True)
    ir = (work / "charmap.ll").read_text()
    check_amd64(amd64, work, ir)
    calls = re.findall(r"\bcall (.*?) @(\w+)\(([^)]*)\)", ir)
    actual = [(name, result, " ".join(a.split()[0] for a in args.split(", ")))
              for result, name, args in calls]
    expected = [(name, *signature) for name, signature in CALLS.items()]
    if actual != expected or "noredzone" not in ir:
        raise ValueError(f"Unexpected AMD64 calls {actual}")
    for row in actual:
        print(*row)
    # Check the actual host object as well as the independent target IR.
    imports = subprocess.check_output(["nm", "-u", work / "charmap.o"], text=True)
    if {line.split()[-1].removeprefix("_") for line in imports.splitlines()} != set(CALLS):
        raise ValueError(f"Unexpected client imports {imports}")
    subprocess.run([cc, work / "tui_second.o", library, "-o", work / "second"], check=True)
    subprocess.run([work / "second"], check=True)
    link = [cc, *(work / (name + ".o") for name in sources[:3])]
    program = work / "charmap"
    subprocess.run([*link, library, "-o", program], check=True)
    subprocess.run([program], check=True)
    before = program.read_bytes()
    observe = check_arguments(flags, work, library)
    check_clear_registers(amd64, work)
    check_layout(flags, work, header, program, before)
    # Failed links use a new destination. Keep the working file runnable.
    truncated = work / "truncated.a"
    truncated.write_bytes(library.read_bytes()[:24])
    foreign = foreign_archive(core, work, cc)
    check_direct(flags, work, library, foreign, program, before, observe)
    for reason, inputs, cause in (
            ("missing", [], "undefined (?:symbols?|reference)"),
            ("damaged", [truncated], "malformed archive|file format not recognized"),
            ("wrong-cpu", [foreign], "found architecture|file in wrong format|incompatible|machine type")):
        trial = work / reason
        failed = subprocess.run([*link, *inputs, "-o", trial], text=True, capture_output=True)
        (work / (reason + ".log")).write_text(failed.stderr)
        diagnostic = failed.stderr
        if inputs:
            path = re.escape(str(inputs[0]))
            diagnostic = "\n".join(line for line in diagnostic.splitlines()
                                   if re.search(rf"""(?:^|[\s:'"]){path}(?=$|[\s:'"(])""", line))
        elif "tui_init" not in diagnostic:
            raise ValueError(f"Missing TUI import diagnostic: {diagnostic}")
        if not failed.returncode or trial.exists() or not re.search(cause, diagnostic.lower()):
            raise ValueError(f"Expected a {reason} library refusal: {failed.stderr}")
        if program.read_bytes() != before:
            raise ValueError("Changed saved image")
        subprocess.run([program], check=True)
        print(f"{reason}: refused, saved CHARMAP unchanged and runnable")
    # Compile both checks again with the unmodified installed header.
    for name in ("check_charmap", "charmap_abi"):
        obj = work / (name + "-retry.o")
        subprocess.run([*flags, "-c", work / (name + ".c"), "-o", obj], check=True)
        if obj.read_bytes() != (work / (name + ".o")).read_bytes():
            raise ValueError(f"{name}: changed object on valid retry")
    observe("charmap", 0, retry=True)
    if (sys.platform == "linux" and (work / "charmap-observed-retry").read_bytes() !=
            (work / "charmap-observed").read_bytes()):
        raise ValueError("Changed observed client on valid retry")
    subprocess.run([*link[:-1], work / "check_charmap-retry.o", library, "-o", work / "retry"],
                   check=True)
    subprocess.run([work / "retry"], check=True)
    if program.read_bytes() != before:
        raise ValueError("Retry changed saved image")
    print("Valid retry passed with identical LP64 checker objects")
    for path in [include / header, library, foreign, *(work / (name + ".o") for name in sources),
                 work / "charmap_args.o", program, work / "charmap-observed", work / "retry",
                 work / "charmap-observed-retry"]:
        data = path.read_bytes()
        label = path.relative_to(work) if path.is_relative_to(work) else path
        print(label, len(data), sha256(data).hexdigest())
    print("Core second client and CHARMAP passed, U+250C at (7,2)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--core", type=Path, default=Path("../Core"))
    args = parser.parse_args()
    Path(".build").mkdir(exist_ok=True)
    work = Path(mkdtemp(dir=".build", prefix="charmap-"))
    print("Host evidence", work, flush=True)
    check(args.core, work)
