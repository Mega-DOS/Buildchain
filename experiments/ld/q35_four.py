"""experiments/ld/q35_four.py | Exercise both LD builds on Q35.

Only the observer frames exported copies. See README.md for the Core
and seed requirements. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from direct import (FILL, FOUR, HELPER, LIMIT, PROGRAM, THIRD, counted, expected,
                    four_failures, four_image, padded_caller)
from test.q35.execution.check_compiler import ERROR, OK, get, put
from test.q35.execution.check_streams import command
from test.q35.execution.check_toolchain import Boot, incomplete
from test.q35.execution.compiler_output import proof_reply
from test.q35.execution.toolchain import balanced, drop, identity
from test.q35.startup.check_guest import require
from test.self_host import checkout, qualify
from test.toolchain import LOCK, TOOLS
from tools.build.ports import CPUS, check_program
from tools.build.program import _image
from tools.qemu.q35 import STANDARD_VGA, guest

ROOT = Path(__file__).resolve().parents[2]
NAMES = ("CALLER", "HELPER", "DRAW", "GLYPH")
SINGLE = b".text\n.globl program_main\nprogram_main:\n movq $42, %rax\n retq\n"


def load(build, record):
    """Check local candidates separately from Core's pinned, clean seeds."""
    writer = Path(os.environ["MD_CORE"]).resolve()
    require(checkout(writer) == (TOOLS["LD"]["core"], False), "Unexpected Core writer")
    revision, dirty = checkout(ROOT)
    sources, cross, pins = {}, {}, {}
    record.update(candidate=revision, candidate_dirty=dirty, cross={}, host_rebuild=pins)
    for kind in ("AS", "LD"):
        name = kind.lower()
        path = ROOT / ".build" / name
        code = ROOT / "experiments" / name
        sources[kind] = (code / "bootstrap.c").read_bytes()
        image = cross[kind] = (path / (kind + ".EXE")).read_bytes()
        check_program(image, CPUS["x86_64"], kind)
        manifest = json.loads((path / "manifest.json").read_text())
        expected = dict(identity(image), file=kind + ".EXE", experiment=name,
                        target="x86_64-q35", core=TOOLS[kind]["core"], buildchain=revision,
                        source_sha256=identity((code / (name + ".c")).read_bytes())["sha256"])
        require(expected.items() <= manifest.items(), f"Stale {kind} build")
        record["cross"][kind] = manifest

    # Establish all intermediate hashes without using the guest or a
    # candidate linker as the reference for its own rebuild.
    with TemporaryDirectory() as temp:
        work = Path(temp)
        base = build / "experiments"
        for stage in ("CC", "AS", "LD"):
            unit = base / TOOLS[stage]["experiment"] / (stage.lower() + ".c")
            subprocess.run(["clang", "-std=c23", "-O2", "-Wall", "-Wextra", "-Werror",
                            "-iquote", writer / "test/guest/x86_64", unit,
                            base / "as/host_streams.c", "-o", work / stage], check=True)
        for kind, data in sources.items():
            pins[kind] = {}
            for stage, room in (("CC", 448), ("AS", 128), ("LD", 96)):
                data = subprocess.run([work / stage, str(room * 1024), "512"], input=data,
                                      capture_output=True, check=True, timeout=30).stdout
                pins[kind][stage] = identity(data)
    return cross, sources


def exercise(boot, label, assembler, linker):
    port = boot.port
    folder = boot.folder / label
    folder.mkdir()
    good = four_image()

    def assemble(name, source, room="4K"):
        put(port, "SRC", source)
        command(port, f"create {name} {room}")
        command(port, "create LOG 512")
        row = boot.run(f"run {assembler} SRC {name} LOG")
        log = get(port, "LOG", folder / (name + ".log"))
        require(log == b"assembled\r\n", f"{name} AS log {log!r}")
        require(get(port, "SRC", folder / (name + ".s")) == source, f"Changed {name} source")
        obj = get(port, name, folder / (name + ".obj"))
        row.update(case=name, object=identity(obj))
        drop(port, "SRC", "LOG")
        return obj

    def link(case, data, image=good, error=None):
        dest = "GOOD" if case == "forward" else "OUT"
        target = folder / case
        target.mkdir()
        put(port, "PACK", data)
        short = error == b"output full"
        command(port, f"create {dest} {len(image)-int(short)}")
        command(port, "create LOG 512")
        row = boot.run(f"run {linker} PACK {dest} LOG", ERROR if error else OK)
        log = get(port, "LOG", target / "ld.log")
        require(log == (error or b"linked") + b"\r\n", f"{case} LD log {log!r}")
        require(get(port, "PACK", target / "input.bin") == data, f"{case} input changed")
        row.update(case=case, input=identity(data), diagnostic=log.decode())
        if error:
            prefix = incomplete(port, dest, target / "prefix.bin", linker)
            require(prefix == (image[:-1] if short else b""), f"{case} wrong prefix")
            row["prefix"] = identity(prefix)
            require(get(port, "GOOD", target / "retained.exe") == good, f"{case} lost GOOD")
            boot.run("run GOOD", proof_reply(42))
        else:
            actual = get(port, dest, target / "unit.exe")
            require(actual == image, f"{case} program differs from reference")
            check_program(actual, CPUS["x86_64"], case)
            row["program"] = identity(actual)
            boot.run("run " + dest, proof_reply(42))
        drop(port, "PACK", "LOG")
        if dest != "GOOD":
            drop(port, dest)

    objects = [assemble(name, source) for name, source in zip(NAMES, FOUR)]
    link("forward", counted(*objects))
    link("reverse", counted(*reversed(objects)))
    text = bytes.fromhex("e8 07000000 cd80 0f0b cccccc 48c7c0 2a000000 c3")
    raw = _image([(b".text", text, len(text), 0x60000020)], 4096, 16384)
    for name, source in (("SINGLE", SINGLE), ("PROGRAM", PROGRAM + SINGLE)):
        link("raw-" + name, assemble(name, source), raw)
        drop(port, name)
    group = [objects[0], assemble("LEAF", HELPER)]
    for name in ("two", "three"):
        if name == "three":
            group.append(assemble("EXTRA", THIRD))
        image = expected(len(group) == 3)
        link(name, counted(*group), image)
        link(name + "-reverse", counted(*reversed(group)), image)
    drop(port, "LEAF", "EXTRA")

    # Both boundary inputs contain four actual guest AS products. Only
    # the caller's initialized data changes by one byte.
    padded = assemble("FULL", padded_caller(), "128K")
    longer = assemble("OVER", padded_caller(1), "128K")
    full = counted(padded, *objects[1:])
    over = counted(longer, *objects[1:])
    require((len(full), len(over)) == (LIMIT, LIMIT+1), "Wrong framing cost")
    large = four_image(FILL)
    link("exact", full, large)
    link("over", over, large, b"object limit")
    link("short", full, large, b"output full")
    original = get(port, "FULL", folder / "FULL.retained")
    require(original == padded and get(port, "OVER", folder / "OVER.retained") == longer,
            "A boundary object changed")
    link("exact-retry", counted(original, *objects[1:]), large)
    drop(port, "FULL", "OVER")
    for case, bad, why in four_failures(*objects):
        link("reject-" + case, bad, error=why)
    retained = [get(port, name, folder / (name + ".retained")) for name in NAMES]
    require(objects == retained, "A guest AS buffer changed")
    link("retry", counted(*retained))
    require(get(port, "GOOD", folder / "saved.exe") == good, "Retry changed GOOD")
    boot.run("run GOOD", proof_reply(42))
    drop(port, *NAMES, "GOOD", assembler, linker)
    require(port.line(b"buffers") == boot.empty, f"{label} leaked buffers")
    boot.record[label] = balanced(port, boot.initial, label)


def run(machine, disk, folder, images, inputs, record):
    cross, sources = inputs
    folder = folder / "trial"
    folder.mkdir()
    with guest(*machine, disk, extra=STANDARD_VGA, evidence_dir=folder) as port:
        boot = Boot(port, folder, record)
        for name, image in cross.items():
            put(port, name, image)
        exercise(boot, "cross-built", "AS", "LD")
        for name, image in images.items():
            put(port, name, image)
        for name, source in sources.items():
            boot.build(name, source, {k: k for k in images}, "NEW" + name,
                       record["host_rebuild"][name])
        drop(port, *images)
        command(port, "run LD", "RUN refused No such buffer")
        exercise(boot, "rebuilt", "NEWAS", "NEWLD")
        for path in (folder / "cross-built").rglob("*"):
            other = folder / "rebuilt" / path.relative_to(folder / "cross-built")
            if path.is_file():
                require(path.read_bytes() == other.read_bytes(), f"Builds differ at {path}")
        record["final"] = balanced(port, boot.initial, "final")


if __name__ == "__main__":
    qualify("four", "Four ordinary objects", LOCK["revision"], {"apple": TOOLS},
            {"exit": 42, "limit": LIMIT}, load, run)
