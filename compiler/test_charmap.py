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
from tempfile import mkdtemp

HERE = Path(__file__).resolve().parent
# Independently expected System V AMD64 integer-class arguments, in order.
CALLS = {
    "tui_init": ("zeroext i1", "ptr i32 i32 ptr i64"),
    "tui_clear": ("void", "ptr i64"),
    "glyph_column": ("i32", "i32"),
    "tui_label": ("zeroext i1", "ptr i64 i64 ptr i64 i64"),
    "tui_cursor": ("void", "ptr i32 i32"),
}


def check(core, work):
    header = Path("md/executive/tui.h")
    include = work / "include"
    (include / header).parent.mkdir(parents=True)
    shutil.copyfile(core / "executive/include/public" / header, include / header)
    library = core / ".build/libmdtui.a"
    cc = os.getenv("CLANG", "clang")
    builtins = subprocess.check_output([cc, "-print-resource-dir"], text=True).strip()
    flags = [cc, "-std=c23", "-Os", "-Wall", "-Wextra", "-Werror", "-ffreestanding",
             "-nostdinc", "-isystem", Path(builtins) / "include", "-I", include]
    amd64 = [*flags, "-target", "x86_64-unknown-none-elf", "-mno-red-zone", "-fno-stack-protector"]
    sources = ["charmap", "glyph_column", "check_charmap", "tui_second"]
    for name in sources:
        src = (core / "executive/test" if name == "tui_second" else HERE) / (name + ".c")
        local = work / src.name
        shutil.copyfile(src, local)
        subprocess.run([*flags, "-c", local, "-o", work / (name + ".o")], check=True)
        subprocess.run([*amd64, "-S", "-emit-llvm", local, "-o", work / (name + ".ll")], check=True)
    subprocess.run([*amd64, "-S", work / "charmap.c", "-o", work / "charmap.s"], check=True)
    ir = (work / "charmap.ll").read_text()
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
    # Failed links use a new destination. Keep the working file runnable.
    truncated = work / "truncated.a"
    truncated.write_bytes(library.read_bytes()[:24])
    for reason, inputs in (("missing", []), ("damaged", [truncated])):
        failed = subprocess.run([*link, *inputs, "-o", work / reason], capture_output=True)
        (work / (reason + ".log")).write_bytes(failed.stderr)
        cause = b"tui_init" if reason == "missing" else b"truncated.a"
        if not failed.returncode or cause not in failed.stderr:
            raise ValueError(f"Expected a {reason} library refusal")
        if program.read_bytes() != before:
            raise ValueError("Changed saved image")
        subprocess.run([program], check=True)
    subprocess.run([*link, library, "-o", work / "retry"], check=True)
    subprocess.run([work / "retry"], check=True)
    for path in [include / header, library, *sorted(work.glob("*.o")), program]:
        data = path.read_bytes()
        print(path.name, len(data), sha256(data).hexdigest())
    print("Core second client and CHARMAP passed, U+250C at (7,2)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--core", type=Path, default=Path("../Core"))
    args = parser.parse_args()
    Path(".build").mkdir(exist_ok=True)
    work = Path(mkdtemp(dir=".build", prefix="charmap-"))
    print("Host evidence", work, flush=True)
    check(args.core, work)
