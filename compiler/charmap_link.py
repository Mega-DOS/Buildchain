"""compiler/charmap_link.py | Resolve CHARMAP from four real host objects.

check_charmap.o is the host entry and independent result checker. It is
outside the four application objects. See charmap_link.md for the native gap.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
from hashlib import sha256
import os
from pathlib import Path
import re
import resource
import signal
import subprocess
import sys

# Keep this independent of compiler IR and of the installed archive index.
TUI = {"tui_init", "tui_clear", "tui_label", "tui_cursor"}
FIELD = {"field_begin", "field_edit", "field_finish", "field_insert", "field_next"}
IMPORTS = {
    "charmap.o": TUI | {"glyph_column"},
    "glyph_column.o": set(),
    "tui.o": FIELD,
    "field.o": set(),
    "check_charmap.o": {"program_main", "glyph_column"},
}
PROVIDERS = {"program_main": "charmap.o", "glyph_column": "glyph_column.o",
             **dict.fromkeys(TUI, "tui.o"), **dict.fromkeys(FIELD, "field.o")}


def members(work, library):
    ar = os.getenv("AR", "ar")
    names = subprocess.check_output([ar, "t", library], text=True).splitlines()
    # Ask for the named members only. Never unpack arbitrary archive paths.
    for name in ("tui.o", "field.o"):
        if names.count(name) != 1:
            raise ValueError(f"Expected exactly one {name} in {library}")
        data = subprocess.check_output([ar, "p", library, name])
        (work / name).write_bytes(data)
        print(name, len(data), sha256(data).hexdigest())


def symbols(path):
    output = subprocess.check_output(["nm", "-g", path], text=True)
    for line in output.splitlines():
        kind, name = line.split()[-2:]
        yield kind, name.removeprefix("_") if sys.platform == "darwin" else name


def check_providers(work, program, trace):
    definitions = {}
    for obj, expected in IMPORTS.items():
        imports = set()
        for kind, name in symbols(work / obj):
            if kind == "U":
                imports.add(name)
            elif name in PROVIDERS:
                if kind != "T" or name in definitions:
                    raise ValueError(f"{obj}: ambiguous or non-code provider for {name}")
                definitions[name] = obj
        if imports != expected:
            raise ValueError(f"{obj}: unexpected import differences {imports ^ expected}")
        print(obj, "imports", *sorted(imports))
    if definitions != PROVIDERS:
        raise ValueError(f"Wrong object providers: {definitions}")

    # Check the linked program as well as the inputs. On ELF, require the
    # actual linker's account of each definition and each consumer.
    linked = {name for kind, name in symbols(program) if kind == "T"}
    if PROVIDERS.keys() - linked:
        raise ValueError(f"Missing linked code: {PROVIDERS.keys() - linked}")
    if sys.platform == "linux":
        expected = [f"{work / obj}: definition of {name}" for name, obj in PROVIDERS.items()]
        expected += [f"{work / obj}: reference to {name}"
                     for obj, imports in IMPORTS.items() for name in imports]
        # GNU ld prefixes each line with its own path. LLD omits that prefix.
        lines = [line if line.startswith(str(work) + "/") else line.partition(": ")[2]
                 for line in trace.splitlines() if ": definition of " in line or ": reference to " in line]
        if sorted(lines) != sorted(expected):
            raise ValueError(f"Unexpected direct link trace: {trace}")


def check_capacity(flags, work, providers):
    # Redirect the init call only. The installed code decides whether it fits.
    cc = flags[0]
    caller = work / "charmap.o"
    options = ["-Wl,--wrap=tui_init"]
    if sys.platform == "darwin":
        caller = work / "capacity-client.o"
        subprocess.run([*flags, "-Dtui_init=__wrap_tui_init", "-c",
                        work / "charmap.c", "-o", caller], check=True)
        options = ["-D__real_tui_init=tui_init"]
    test = work / "capacity"
    subprocess.run([*flags, *options, caller, work / "glyph_column.o",
                    Path(__file__).with_name("charmap_capacity.c"), *providers, "-o", test],
                   check=True)
    subprocess.run([test], check=True)
    print("Real client destination: 2000 cells, 1999 refused with frame intact, 2000 reproduced")


def bounded_link(command, output, limit, image):
    # Linux ld.bfd can report success after a partial write. Bound only
    # the child, disable core files and require a complete image separately.
    def bound():
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))
        signal.signal(signal.SIGXFSZ, signal.SIG_IGN)

    result = subprocess.run([*command, "-o", output], preexec_fn=bound,
                            text=True, capture_output=True)
    output.with_suffix(".log").write_text(result.stderr)
    if result.returncode and not re.search("file too large|file size limit exceeded",
                                           result.stderr.lower()):
        raise ValueError(f"Unrelated link failure: {result.stderr}")
    if result.returncode or output.stat().st_size < len(image):
        if output.exists():
            output.chmod(0o600)
            if output.stat().st_size > limit or (not result.returncode and output.stat().st_size != limit):
                raise ValueError("Unexpected output extent at file limit")
        print(f"Host image incomplete at {limit} bytes, linker status {result.returncode}")
        return False
    return output.read_bytes() == image


def check_direct(flags, work, library, foreign, saved, before, observe):
    members(work, library)
    client, helper = work / "charmap.o", work / "glyph_column.o"
    checker = work / "check_charmap.o"
    tui, field = work / "tui.o", work / "field.o"
    cc = flags[0]
    command = [cc, client, helper, checker, tui, field]
    direct = work / "direct-link"
    trace = []
    if sys.platform == "linux":
        trace = [f"-Wl,--trace-symbol={name}" for name in sorted(PROVIDERS)]
    linked = subprocess.run([*command, *trace, "-o", direct], text=True, capture_output=True)
    report = linked.stdout + linked.stderr
    (work / "providers.log").write_text(report)
    linked.check_returncode()
    check_providers(work, direct, report)
    image = direct.read_bytes()
    if sys.platform == "linux" and image != before:
        raise ValueError("Direct and installed archive images differ")
    subprocess.run([direct], check=True)
    observe("direct", 0, members=(tui, field))
    check_capacity(flags, work, (tui, field))

    def preserved():
        for path, data in ((saved, before), (direct, image)):
            if path.read_bytes() != data:
                raise ValueError(f"Changed saved program {path}")
            subprocess.run([path], check=True)

    wrong = foreign.parent / "field.o"
    if wrong.read_bytes() != subprocess.check_output([os.getenv("AR", "ar"), "p", foreign, "field.o"]):
        raise ValueError("Wrong-CPU member differs from the foreign archive")
    missing = "undefined (?:symbols?|reference)"
    duplicate = "duplicate symbol|multiple definition"
    for name, objects, symbol, cause in (
            ("no-helper", [tui, field], "glyph_column", missing),
            ("no-tui", [helper, field], "tui_init", missing),
            ("no-field", [helper, tui], "field_next", missing),
            ("duplicate", [helper, tui, field, helper], "glyph_column", duplicate),
            ("duplicate-tui", [helper, tui, field, tui], "tui_label", duplicate),
            ("foreign-field", [helper, tui, wrong], str(wrong),
             "found architecture|file in wrong format|incompatible|machine type")):
        trial = work / name
        failed = subprocess.run([cc, client, checker, *objects, "-o", trial],
                                text=True, capture_output=True)
        (work / (name + ".log")).write_text(failed.stderr)
        if (failed.returncode <= 0 or trial.exists() or symbol not in failed.stderr or
                not re.search(cause, failed.stderr.lower())):
            raise ValueError(f"Expected {name} refusal for {symbol}: {failed.stderr}")
        preserved()
        print(name, "refused, saved programs unchanged and runnable")

    retry = work / "direct-retry"
    if sys.platform == "linux":
        if bounded_link(command, work / "short.incomplete", len(image) - 1, image):
            raise ValueError("Accepted a short direct image")
        preserved()
        if not bounded_link(command, retry, len(image), image):
            raise ValueError("Direct link failed at exact fit")
    else:
        subprocess.run([*command, "-o", retry], check=True)
        if retry.read_bytes() != image:
            raise ValueError("Direct retry differs from the working program")
    subprocess.run([retry], check=True)
    preserved()
    print("Direct link and retry", len(image), sha256(image).hexdigest())
