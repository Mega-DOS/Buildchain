"""Rebuild the AMD64 Linux compiler with an existing counted-stream CC.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
import argparse
import os
from pathlib import Path
import platform
import re
import sys
import tempfile
from time import perf_counter_ns

import linux
import selfhost


MANIFEST = selfhost.HERE / "rebuild-sources.txt"
SOURCE_KEY = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_][A-Za-z0-9_.-]*)*")


def source_inventory(audit, directory):
    manifest = MANIFEST.read_bytes()
    manifest_copy = audit.write("compiler.sources", manifest, "record raw-source manifest", [MANIFEST])
    audit.report["source_manifest"] = {"path": str(MANIFEST), "snapshot": manifest_copy.name,
                                       **linux.identity(manifest)}
    keys = manifest.decode("ascii").splitlines()
    # The counted header format permits 31 distinct keys of up to 63 bytes.
    if (keys[:2] != ["selfhost.c", "cc.c"] or len(keys) > 32 or len(set(keys)) != len(keys)
            or any(len(key) > 63 or not SOURCE_KEY.fullmatch(key) for key in keys)):
        raise ValueError(f"invalid raw-source manifest: {MANIFEST}")
    directory = directory.resolve(strict=True)
    paths = []
    for key in keys:
        path = directory / key
        try:
            resolved = path.resolve(strict=True)
        except FileNotFoundError as exc:
            raise ValueError(f"missing compiler source: {path}") from exc
        if resolved != path or not resolved.is_file():
            raise ValueError(f"invalid compiler source: {path}")
        paths.append(resolved)
    audit.protect(*paths)
    return paths[0], list(zip(keys[1:], paths[1:]))


def rebuild(args, audit):
    work = audit.work
    audit.report["driver"].append(selfhost.file_identity(Path(__file__).resolve()))
    audit.report["initial_directory"] = sorted(path.name for path in work.iterdir())
    audit.protect(MANIFEST, args.compiler, args.stream_object, Path(sys.executable),
                  *(Path(row["path"]) for row in audit.report["driver"]))
    root, headers = source_inventory(audit, args.source_dir)
    candidate = selfhost.compiler_input(audit, args.compiler, "candidate")
    support = args.stream_object.resolve(strict=True)
    if not support.is_file():
        raise ValueError(f"stream support is not a regular object file: {support}")
    data = support.read_bytes()
    audit.report["stream_support"] = {"path": str(support), **linux.identity(data)}
    system = audit.write("system.o", data, "import fixed stream object", [support])
    clang, assembler, linker = selfhost.fixed_tools(audit, args.clang)
    translation = audit.report["translation"] = {}
    raw = selfhost.translate_counted(audit, candidate, root, headers, "compiler", translation)
    image = selfhost.assemble_and_link(audit, clang, assembler, linker, "compiler", raw, system)
    selfhost.qualify_compiler(audit, clang, assembler, linker, system, image)
    selfhost.publish_executable(audit, image)


def main():
    started = perf_counter_ns()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True, type=Path, help="existing counted-stream CC")
    parser.add_argument("--source-dir", default=selfhost.HERE, type=Path,
                        help="original source tree rooted at the directory containing selfhost.c")
    parser.add_argument("--stream-object", required=True, type=Path, help="fixed Linux stream adapter object")
    parser.add_argument("--clang", default=os.environ.get("CLANG", "clang"), help="object link driver")
    parser.add_argument("-o", "--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        if platform.system() != "Linux" or platform.machine() != "x86_64":
            raise ValueError("AMD64 Linux is required")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output = args.output.parent.resolve(strict=True) / args.output.name
        work = Path(tempfile.mkdtemp(prefix=f".{args.output.name}.", dir=args.output.parent))
        print(work, flush=True)
        audit = selfhost.Audit(work, args.output, "rebuild", started)
        try:
            rebuild(args, audit)
        except (OSError, ValueError) as exc:
            audit.finish(str(exc))
            raise
    except (OSError, ValueError) as exc:
        print(f"rebuild.py: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
