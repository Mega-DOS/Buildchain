"""Build an AMD64 Linux program from the production compiler's byte streams.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
import argparse
import os
import platform
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path


HERE = Path(__file__).resolve().parent
ADAPTER = HERE.parent / "experiments/ld/bootstrap_host.c"
ASSEMBLY_LIMIT = 32768
CFLAGS = ("-std=c23", "-Wall", "-Wextra", "-Werror", "-O2")


def tool(name):
    path = shutil.which(name)
    if path is None:
        raise ValueError(f"tool not found: {name}")
    return Path(path).absolute()


def command(args, output, diagnostics, source=None):
    result = subprocess.run(args, input=source, capture_output=True)
    output.write_bytes(result.stdout)
    diagnostics.write_bytes(result.stderr)
    if result.returncode:
        sys.stderr.buffer.write(result.stderr)
        raise ValueError(f"{Path(args[0]).name} exited with status {result.returncode}")
    return result.stdout


def elf_assembly(raw):
    # Preserve CC instructions and labels. GNU as needs ELF section metadata.
    raw = raw.removeprefix(b".role program\n")
    raw = raw.replace(b"\n.bss\n", b"\n.bss\n.balign 8\n")
    return raw + b'.section .note.GNU-stack,"",@progbits\n'


def publish(image, destination):
    try:
        mode = destination.lstat().st_mode
    except FileNotFoundError:
        pass
    else:
        if not stat.S_ISREG(mode):
            raise ValueError(f"output is not a regular file: {destination}")
        image.chmod(stat.S_IMODE(mode))
    os.replace(image, destination)


def build(args, work):
    clang = tool(args.clang)
    assembler = tool("as")
    linker = tool("ld")
    compiler = work / "CC"
    command([clang, *CFLAGS, HERE / "cc.c", ADAPTER, "-o", compiler],
            work / "bootstrap.out", work / "bootstrap.log")

    objects = []
    for index, source in enumerate(args.sources):
        raw = command([compiler, str(args.assembly_limit), "4096"], work / f"{index}.s",
                      work / f"{index}.cc.log", source.read_bytes())
        adapted = work / f"{index}.elf.s"
        adapted.write_bytes(elf_assembly(raw))
        obj = work / f"{index}.o"
        command([assembler, "--64", "-o", obj, adapted],
                work / f"{index}.as.out", work / f"{index}.as.log")
        objects.append(obj)

    runtime = work / "runtime.o"
    runtime_flags = ("-DCOUNTED_STREAMS",) if args.stream else ()
    command([clang, *CFLAGS, *runtime_flags, "-c", HERE / "linux_runtime.c", "-o", runtime],
            work / "runtime.out", work / "runtime.log")
    image = work / "image"
    command([clang, f"--ld-path={linker}", "-v", "-no-pie", "-Wl,-z,noexecstack",
             "-o", image, *objects, runtime], work / "link.out", work / "link.log")
    publish(image, args.output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--output", type=Path, required=True)
    parser.add_argument("--clang", default=os.environ.get("CLANG", "clang"))
    parser.add_argument("--assembly-limit", type=int, default=ASSEMBLY_LIMIT,
                        help="capacity in bytes of each CC assembly output stream")
    parser.add_argument("--stream", action="store_true",
                        help="use stream_main and map its counted streams to Linux stdio")
    parser.add_argument("sources", type=Path, nargs="+")
    args = parser.parse_args()
    if not 0 <= args.assembly_limit <= ASSEMBLY_LIMIT:
        parser.error(f"--assembly-limit must be between 0 and {ASSEMBLY_LIMIT}")

    try:
        if platform.system() != "Linux" or platform.machine() != "x86_64":
            raise ValueError("AMD64 Linux is required")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix=f".{args.output.name}.", dir=args.output.parent))
        print(work, flush=True)
        build(args, work)
    except (OSError, ValueError) as exc:
        print(f"linux.py: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
