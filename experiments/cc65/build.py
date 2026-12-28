"""Cross-build one ordinary x86-64 program for the Core #65 experiment.

Use the pinned Core checkout for the provisional ABI, entry stub and streams.
See README.md for the host tools and the limits of the resulting compiler.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import hashlib
import json
import os
from pathlib import Path
from struct import unpack_from
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
CORE = Path(os.environ.get("MD_CORE", ROOT.parent / "Core")).resolve()
CORE_REV = "ac82d547e7a8ab3bd1ab0c38ef29e6761cb0c3ab"
SOURCE = Path(__file__).with_name("cc.c").resolve()
STACK = 256 * 1024
OUTPUT = ROOT / ".build" / "cc65"


def git(root, *args):
    return subprocess.check_output(["git", "-C", root, *args], text=True).strip()


def check_core():
    if not (CORE / "tools/build/program.py").is_file():
        raise SystemExit("Set MD_CORE to a Mega-DOS/Core checkout at " + CORE_REV)
    if git(CORE, "rev-parse", "HEAD") != CORE_REV or git(
        CORE, "status", "--porcelain", "--", "tools/build", "drivers/tools",
        "hal/tools", "test/guest/x86_64"
    ):
        raise SystemExit("This experiment needs the unmodified Core build inputs at " + CORE_REV)


check_core()
sys.path.insert(0, str(CORE))
from tools.build.build import linker, user_start
from tools.build.ports import CPUS, Port, check_object, check_program
from tools.build.program import _image
from tools.build.x86_native import assemble, native_assembly, native_ir

PORT = Port(CPUS["x86_64"], "q35")
ENTRY = Path("test/guest/x86_64/start.S")


def image(data):
    """Rewrap our fixed LLD link. Every referenced virtual address must survive."""
    pe, = unpack_from("<I", data, 60)
    opt = pe + 24
    table = opt + 240
    if (data[pe:pe+6] != b"PE\0\0\x64\x86" or table + 120 > len(data)
            or unpack_from("<H12xHH", data, pe + 6) != (3, 240, 0x23)
            or unpack_from("<H", data, opt)[0] != 0x20b
            or unpack_from("<IIQII", data, opt+16) != (4096, 4096, 0x40000000, 4096, 512)
            or unpack_from("<H", data, opt+68)[0] != 1
            or unpack_from("<QQ", data, opt+72) != (STACK, STACK)
            or unpack_from("<I", data, opt+108)[0] != 16 or any(data[opt+112:table])):
        raise ValueError("Expected a fixed AMD64 link with no data directories")

    size, offset = unpack_from("<II", data, opt+56)
    if offset < table+120 or offset % 512:
        raise ValueError("Incorrect header extent")
    sections = []
    rva = 4096
    for index, (name, flags) in enumerate(((b".text", 0x60000020), (b".rdata", 0x40000040),
                                           (b".data", 0xc0000040))):
        row = table + 40*index
        extent, address, raw, start = unpack_from("<IIII", data, row+8)
        if (data[row:row+8] != name.ljust(8, b"\0") or any(data[row+24:row+36])
                or unpack_from("<I", data, row+36)[0] != flags or not extent or address != rva
                or start != offset or not raw or raw % 512 or start + raw > len(data)
                or raw > (extent+511)//512*512 or (index < 2 and raw < extent)):
            raise ValueError(f"Unexpected layout for {name!r}")
        # LLD includes uninitialized variables in the writable section's virtual tail.
        sections.append((name, data[start:start+min(raw, extent)], extent, flags))
        rva += (extent+4095)//4096*4096
        offset += raw
    if rva != size or offset != len(data):
        raise ValueError("Unaccounted virtual extent or trailing bytes")
    program = _image(sections, 4096, STACK)
    check_program(program, PORT.cpu, SOURCE)
    return program


def build(work):
    start = work / "start.obj"
    obj = work / "cc.obj"
    raw = work / "cc.linked"
    user_start(PORT, ENTRY, start, "start", "program_main")
    cpu = PORT.cpu
    compiler = cpu.compiler()
    flags = compiler + cpu.flags() + ["-Os", "-iquote", str(CORE / ENTRY.parent)]
    native_ir(flags, SOURCE)
    code = native_assembly(flags, SOURCE, work / "cc.s")
    assemble(compiler[0], code, obj)
    check_object(SOURCE, cpu, obj)
    link = linker()
    subprocess.run(link + ["/entry:start", "/nodefaultlib", "/fixed", "/base:0x40000000",
                           "/subsystem:native", "/timestamp:0", f"/stack:{STACK},{STACK}",
                           "/out:" + str(raw), start, obj], check=True)
    program = image(raw.read_bytes())
    metadata = {
        "experiment": "cc65",
        "target": "x86_64-q35",
        "core": CORE_REV,
        "buildchain": git(ROOT, "rev-parse", "HEAD"),
        "dirty": bool(git(ROOT, "status", "--porcelain")),
        "source_sha256": hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
        "clang": subprocess.check_output([compiler[0], "--version"], text=True).splitlines()[0],
        "lld": subprocess.check_output(link + ["--version"], text=True).splitlines()[0],
        "file": "CC.EXE",
        "bytes": len(program),
        "sha256": hashlib.sha256(program).hexdigest(),
    }
    return program, metadata


def publish(output=OUTPUT):
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as temp:
        work = Path(temp)
        binary, manifest = build(work)
        (work / "CC.EXE").write_bytes(binary)
        (work / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        # Publish the manifest last. Check its hash before using the named image.
        for name in ("CC.EXE", "manifest.json"):
            (work / name).replace(output / name)
        print(manifest["sha256"], output / "CC.EXE")


if __name__ == "__main__":
    publish()
