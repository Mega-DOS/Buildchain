"""Cross-build the ordinary Stage 0 assembler with the archived Core #65 writer.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
import json
from pathlib import Path
from shutil import copy2
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "cc65"))
import build as seed  # Validates the Core pin before importing any Core code.

SOURCE = HERE / "as.c"
OUTPUT = seed.ROOT / ".build" / "as"


def build(work):
    start, obj, raw = (work / name for name in ("start.obj", "as.obj", "as.linked"))
    seed.user_start(seed.PORT, seed.ENTRY, start, "start", "program_main")
    cpu = seed.PORT.cpu
    compiler = cpu.compiler()
    flags = compiler + cpu.flags() + ["-Os", "-iquote", str(seed.CORE / seed.ENTRY.parent)]
    seed.native_ir(flags, SOURCE)
    code = seed.native_assembly(flags, SOURCE, work / "as.s")
    seed.assemble(compiler[0], code, obj)
    seed.check_object(SOURCE, cpu, obj)
    link = seed.linker()
    subprocess.run(link + ["/entry:start", "/nodefaultlib", "/fixed", "/base:0x40000000",
                           "/subsystem:native", "/timestamp:0", f"/stack:{seed.STACK},{seed.STACK}",
                           "/out:" + str(raw), start, obj], check=True)
    program = seed.image(raw.read_bytes())
    return program, {
        "experiment": "as",
        "target": "x86_64-q35",
        "core": seed.CORE_REV,
        "buildchain": seed.git(seed.ROOT, "rev-parse", "HEAD"),
        "dirty": bool(seed.git(seed.ROOT, "status", "--porcelain")),
        "source_sha256": sha256(SOURCE.read_bytes()).hexdigest(),
        "clang": subprocess.check_output([compiler[0], "--version"], text=True).splitlines()[0],
        "lld": subprocess.check_output(link + ["--version"], text=True).splitlines()[0],
        "file": "AS.EXE",
        "bytes": len(program),
        "sha256": sha256(program).hexdigest(),
    }


def publish(output=OUTPUT):
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as temp:
        work = Path(temp)
        binary, manifest = build(work)
        (work / "AS.EXE").write_bytes(binary)
        (work / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        # Publish identity last. If replacing it fails, restore the previous
        # executable. Readers must still verify the pair across interruptions.
        image = output / "AS.EXE"
        previous = work / "previous"
        if image.exists():
            copy2(image, previous)
        (work / "AS.EXE").replace(image)
        try:
            (work / "manifest.json").replace(output / "manifest.json")
        except OSError:
            if previous.exists():
                previous.replace(image)
            else:
                image.unlink()
            raise
        print(manifest["sha256"], image)


if __name__ == "__main__":
    publish()
