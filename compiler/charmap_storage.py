"""compiler/charmap_storage.py | Check CHARMAP storage at the first tui_init.

See charmap_link.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
from pathlib import Path
import re
import subprocess
import sys


def check_globals(ir):
    """Require actual internal, writable, zero-initialized globals."""
    for name, layout, minimum in (("screen", "%struct.tui_screen", 8),
                                  ("cells", "[2000 x %struct.tui_cell]", 4)):
        prefix = f"@{name} = internal global {layout} zeroinitializer, align "
        match = re.search("^" + re.escape(prefix) + r"(\d+)", ir, re.MULTILINE)
        if not match or int(match[1]) < minimum:
            raise ValueError(f"Unexpected storage for {name}")


def check_init(ir):
    call = re.search(r"\bcall .*?@tui_init\(([^)]*)\)", ir)
    if not call or [arg.split()[-1] for arg in call[1].split(", ")] != [
            "@screen", "80", "25", "@cells", "2000"]:
        raise ValueError("Unexpected tui_init operands")


def check_amd64(flags, work, ir):
    check_globals(ir)
    check_init(ir)
    # Keep the object layout and five argument types. Never run this
    # one-cell displacement with a full 2,000-cell capacity.
    shifted = work / "shifted.c"
    shifted.write_text((work / "charmap.c").read_text().replace("25, cells,", "25, cells + 1,"))
    output = shifted.with_suffix(".ll")
    subprocess.run([*flags, "-S", "-emit-llvm", shifted, "-o", output], check=True)
    wrong = output.read_text()
    check_globals(wrong)
    try:
        check_init(wrong)
    except ValueError as error:
        print("shifted: refused AMD64 cells + 1", error)
    else:
        raise ValueError("Accepted an interior pointer as the array base")

    # Check actual ELF allocations where the host has nm and readelf.
    if sys.platform == "linux":
        obj = work / "charmap-amd64.o"
        subprocess.run([*flags, "-c", work / "charmap.c", "-o", obj], check=True)
        before = obj.read_bytes()
        original = symbols(obj)
        # Either order can fit. Isolate alignment from overlap as well as
        # checking the combined fault at offset one.
        check_placement(24000, 0, 24032, 16)
        for screen, cells, size, alignment, reason in (
                (0, 0, 24032, 16, "overlap"),
                (23992, 0, 24032, 16, "overlap"),
                (0, 1, 24032, 16, "cells alignment"),
                (0, 33, 24064, 16, "cells alignment"),
                (1, 48, 24048, 16, "screen alignment"),
                (0, 48, 24032, 16, "cells bounds"),
                (0, 32, 24031, 16, "cells bounds"),
                (24000, 0, 24031, 16, "screen bounds"),
                (0, 32, 24032, 8, "section alignment")):
            try:
                check_placement(screen, cells, size, alignment)
            except ValueError as error:
                if str(error) != reason:
                    raise
                print("AMD64 refused", screen, cells, size, alignment, reason)
            else:
                raise ValueError(f"Accepted invalid AMD64 placement: {reason}")
        if symbols(obj) != original or obj.read_bytes() != before:
            raise ValueError("Changed AMD64 object on retry")
        print("AMD64 local BSS: screen 32, cells 24000,", len(before), "object bytes")


def check_placement(screen, cells, size, alignment):
    # AMD64 Clang aligns this array to 16 bytes. The cell type alone needs 4.
    if alignment < 16 or alignment & (alignment - 1):
        raise ValueError("section alignment")
    for name, start, length, required in (("screen", screen, 32, 8), ("cells", cells, 24000, 16)):
        if start % required:
            raise ValueError(f"{name} alignment")
        if start < 0 or start + length > size:
            raise ValueError(f"{name} bounds")
    if screen < cells + 24000 and cells < screen + 32:
        raise ValueError("overlap")


def check_bss(obj, found):
    """Bind nm offsets to the actual writable section of the AMD64 object."""
    report = subprocess.check_output(["readelf", "-WSs", obj], text=True)
    obj.with_suffix(".sections").write_text(report)
    # Wide section rows end with offset, size, entry size, flags, link, info, alignment.
    sections = re.findall(r"^ *\[ *(\d+)\] +\.bss +NOBITS +0+ +\w+ +(\w+) +00 +WA +"
                          r"\d+ +\d+ +(\d+) *$", report, re.MULTILINE)
    if len(sections) != 1:
        raise ValueError("Expected a single writable AMD64 .bss")
    index, size, alignment = sections[0]
    for name in ("screen", "cells"):
        rows = [line.split() for line in report.splitlines() if line.endswith(" " + name)]
        if (len(rows) != 1 or rows[0][3:7] != ["OBJECT", "LOCAL", "DEFAULT", index] or
                int(rows[0][1], 16) != found[name]):
            raise ValueError(f"Expected local {name} in AMD64 .bss")
    check_placement(found["screen"], found["cells"], int(size, 16), int(alignment))


def symbols(image, *, linked=False):
    """Locate both private objects independently of what the caller passes."""
    darwin = sys.platform == "darwin"
    command = ["nm", image] if darwin else ["nm", "-S", image]
    report = subprocess.check_output(command, text=True)
    image.with_suffix(".symbols").write_text(report)
    found = {}
    for line in report.splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        name = parts[-1].removeprefix("_") if darwin else parts[-1]
        if name not in ("program_main", "screen", "cells"):
            continue
        if name in found:
            raise ValueError(f"Ambiguous symbol {name}")
        if name == "program_main":
            valid = parts[-2] == "T"
        elif darwin:
            # Mach-O nm omits sizes. Check the host IR before linking too.
            valid = parts[-2] in ("b", "s")
        else:
            valid = parts[-2] == "b" and len(parts) == 4
            if valid and int(parts[1], 16) != (32 if name == "screen" else 24000):
                raise ValueError(f"Wrong size for {name}: {int(parts[1], 16)}")
        if not valid:
            raise ValueError(f"Wrong linked storage: {line}")
        found[name] = int(parts[0], 16)
    if len(found) != 3:
        raise ValueError(f"Missing client symbol in {image}: {found}")
    if sys.platform == "linux" and not linked:
        check_bss(image, found)
    return found


def offsets(image):
    found = symbols(image, linked=True)
    # A PIE can move at launch. Relative distances within one image do not.
    return [str((found[name] - found["program_main"]) % (1 << 64))
            for name in ("screen", "cells")]


def check_capacity(flags, work, providers):
    cc = flags[0]
    darwin = sys.platform == "darwin"
    options = ["-D__real_tui_init=tui_init"] if darwin else ["-Wl,--wrap=tui_init"]
    checker = Path(__file__).with_name("charmap_capacity.c")

    def link(name, src):
        obj = work / (name + ".o")
        if src.name == "charmap.c":
            obj = work / "charmap.o"
        else:
            subprocess.run([*flags, "-c", src, "-o", obj], check=True)
        if darwin:
            ir = subprocess.check_output([*flags, "-S", "-emit-llvm", src, "-o", "-"], text=True)
            check_globals(ir)
            obj = work / (name + "-redirect.o")
            subprocess.run([*flags, "-Dtui_init=__wrap_tui_init", "-c", src, "-o", obj], check=True)
        image = work / name
        subprocess.run([*flags, *options, obj, work / "glyph_column.o", checker,
                        *providers, "-o", image], check=True)
        return [image, *offsets(image)]

    original = work / "charmap.c"
    command = link("capacity", original)
    before = command[0].read_bytes()
    subprocess.run(command, check=True)
    source = original.read_text()
    init = "if (!tui_init(&screen, 80, 25, cells, 2000)) return -1;"
    if source.count(init) != 1:
        raise ValueError("Expected one CHARMAP initialization")
    for name, replacement, status in (
            ("dirty-screen", "if (!screen.cells) screen.cursor_y = 9;\n    " + init, 34),
            ("dirty-tail", "if (!screen.cells) cells[1999].style.paper = 1;\n    " + init, 35),
            ("reuse", "if (screen.cells) cells[0].scalar = 0;\n    " + init, 36),
            ("other-screen", "static struct tui_screen other;\n    " +
             init.replace("&screen", "&other") + "\n    screen = other;", 33),
            ("other-cells", "static struct tui_cell other[2000];\n    " +
             init.replace("cells,", "screen.cells ? cells : other,"), 33),
            ("overlap", init.replace("cells,",
                                     "screen.cells ? cells : (struct tui_cell *)&screen,"), 32),
            ("overcount", init.replace("2000", "2001"), 30)):
        src = work / (name + ".c")
        src.write_text(source.replace(init, replacement))
        probe = link(name, src)
        if name in ("dirty-screen", "dirty-tail", "reuse", "other-screen"):
            # Only send valid ranges to the real, unwrapped library.
            ordinary = work / (name + "-ordinary")
            subprocess.run([cc, work / (name + ".o"), work / "glyph_column.o",
                            work / "check_charmap.o", *providers, "-o", ordinary], check=True)
            subprocess.run([ordinary], check=True)
            print(f"{name}: ordinary render passed")
        actual = subprocess.run(probe).returncode
        if actual != status:
            raise ValueError(f"{name}: expected storage status {status}, got {actual}")
        print(f"{name}: storage observer refused {status}")

    # Never enter a caller whose declaration is smaller than the claimed extent.
    short = work / "short-array.c"
    short.write_text(source.replace("cells[2000]", "cells[1999]"))
    try:
        link("short-array", short)
    except ValueError as error:
        if str(error) not in ("Wrong size for cells: 23988", "Unexpected storage for cells"):
            raise
        print("short-array: refused before entry", error)
    else:
        raise ValueError("Accepted an undersized client array")
    if command[0].read_bytes() != before:
        raise ValueError("Changed saved capacity program")
    subprocess.run(command, check=True)
    print("Real client destination: 2000 cells, 1999 refused with frame intact, 2000 reproduced")
    print("Two fresh processes, zero and writable 32 + 24000 bytes, reused within each",
          len(before), "image bytes")
