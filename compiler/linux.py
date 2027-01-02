"""Build an AMD64 Linux program from named C sources with production CC.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
import argparse
import hashlib
import json
import os
import platform
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from time import perf_counter_ns

import host


HERE = Path(__file__).resolve().parent
ASSEMBLY_LIMIT = 32768
NAMED_LOG_LIMIT = 8192


def identity(data):
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def acquired_headers(capture):
    if not capture.exists():
        return []
    records = capture.read_bytes()
    headers = []
    at = 0
    # Keep complete records if a failed evidence write cut off the last one.
    while at < len(records):
        boundary = records.find(b"\0", at)
        if boundary < 0:
            break
        device, inode, size, path = records[at:boundary].split(b" ", 3)
        start = boundary + 1
        end = start + int(size)
        if end > len(records):
            break
        headers.append({"path": os.fsdecode(path), "device": int(device), "inode": int(inode),
                        "input": capture.name, "offset": start, **identity(records[start:end])})
        at = end
    return headers


class Evidence:
    def __init__(self, work, output):
        self.work = work
        self.report = {"output": str(output), "tools": {}, "support_sources": {},
                       "translations": [], "stages": []}

    def tool(self, key, name, version_prefix, environment=None, version_options=()):
        path = shutil.which(name)
        if path is None:
            raise ValueError(f"tool not found: {name}")
        path = Path(path).absolute()
        version = self.command(f"identify {key}", [path, *version_options, "--version"],
                               f"{key}.version", f"{key}.version.log", environment)
        if version_prefix not in version.partition(b"\n")[0]:
            raise ValueError(f"expected {version_prefix.decode()} from {path}")
        self.report["tools"][key] = {"path": str(path), "realpath": str(path.resolve()),
                                     "version": version.decode(errors="replace").strip()}
        return path

    def command(self, stage, args, output, diagnostics, environment=None):
        started = perf_counter_ns()
        result = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True,
                                env=environment)
        self.report["stages"].append(
            {"stage": stage, "argv": list(map(str, args)), "elapsed_ns": perf_counter_ns() - started,
             "returncode": result.returncode, "stdout": output, "stderr": diagnostics}
        )
        (self.work / output).write_bytes(result.stdout)
        (self.work / diagnostics).write_bytes(result.stderr)
        if result.returncode:
            sys.stderr.buffer.write(result.stderr)
            raise ValueError(f"{stage}: {Path(args[0]).name} exited with status {result.returncode}")
        return result.stdout

    def write_report(self):
        pending = self.work / "report.json.tmp"
        pending.write_text(json.dumps(self.report, indent=2) + "\n", encoding="utf-8")
        pending.replace(self.work / "report.json")

    def finish(self, error=None):
        self.report["error"] = error
        self.report["artifacts"] = {
            file.name: identity(file.read_bytes()) for file in sorted(self.work.iterdir())
            if file.is_file() and file.name not in ("report.json", "report.json.tmp")
        }
        self.write_report()

    def publish(self, image, destination):
        stage = {"stage": "publish", "source": str(image), "destination": str(destination),
                 "returncode": None, "elapsed_ns": None}
        self.report["stages"].append(stage)
        # Record the linked candidate before moving it out of the evidence directory.
        self.finish()
        started = perf_counter_ns()
        try:
            publish_image(image, destination)
        except (OSError, ValueError) as exc:
            stage["returncode"] = 1
            self.report["error"] = str(exc)
            raise
        else:
            stage["returncode"] = 0
        finally:
            stage["elapsed_ns"] = perf_counter_ns() - started
            try:
                self.write_report()
            except OSError as exc:
                # The first report still records the candidate and the pending publication.
                print(f"linux.py: could not update publication evidence: {exc}", file=sys.stderr)


def elf_assembly(raw):
    # Preserve CC instructions and labels. GNU as needs ELF section metadata.
    raw = raw.removeprefix(b".role program\n")
    raw = raw.replace(b"\n.bss\n", b"\n.bss\n.balign 8\n", 1)
    return raw + b'.section .note.GNU-stack,"",@progbits\n'


def publish_image(image, destination):
    try:
        mode = destination.lstat().st_mode
    except FileNotFoundError:
        pass
    else:
        if not stat.S_ISREG(mode):
            raise ValueError(f"output is not a regular file: {destination}")
        if mode & 0o111:
            image.chmod(mode & 0o777)
    if not image.stat().st_mode & 0o111:
        raise ValueError("linked image has no execute permissions")
    os.replace(image, destination)


def build(args, evidence):
    work = evidence.work
    clang_environment = host.clang_environment()
    clang = evidence.tool("clang", args.clang, b"clang version", clang_environment,
                          (host.NO_DEFAULT_CONFIG,))
    assembler = evidence.tool("as", "as", b"GNU assembler")
    linker = evidence.tool("ld", "ld", b"GNU ld")
    objcopy = evidence.tool("objcopy", "objcopy", b"GNU objcopy")
    runtime_source = HERE / "linux_runtime.c"
    # The ordinary entry selects these files directly, without a saved preprocessed source.
    support = [*host.SUPPORT, runtime_source, *sorted((HERE / "parts").glob("*.inc"))]
    evidence.report["support_sources"] = {str(path): identity(path.read_bytes()) for path in support}

    compiler = work / "CC"
    evidence.command("bootstrap", host.command(clang, compiler),
                     "bootstrap.out", "bootstrap.log", clang_environment)
    entry = "stream_main" if args.stream else "program_main"
    entry_prefix = f"function {entry} ".encode()
    entries = []
    objects = []
    search = [arg for directory in args.includes for arg in ("-I", directory.absolute())]
    for index, source in enumerate(args.sources):
        source = source.absolute()
        snapshot = f"{index}.source"
        capture = work / f"{index}.headers"
        translation = {"source": str(source), "input": snapshot, "compiler": compiler.name}
        evidence.report["translations"].append(translation)
        try:
            raw = evidence.command(f"translate {index}",
                                   [compiler, str(args.assembly_limit), str(NAMED_LOG_LIMIT), "--source", source,
                                    "--snapshot", work / snapshot, "--header-evidence", capture,
                                    "--protect-output", args.output, *search], f"{index}.s", f"{index}.cc.log")
        finally:
            translation["headers"] = acquired_headers(capture)
        entries.extend(line for line in (work / f"{index}.cc.log").read_bytes().splitlines()
                       if line.startswith(entry_prefix))
        adapted = work / f"{index}.elf.s"
        adapted.write_bytes(elf_assembly(raw))
        obj = work / f"{index}.o"
        evidence.command(f"assemble {index}", [assembler, "--64", "-o", obj, adapted],
                         f"{index}.as.out", f"{index}.as.log")
        objects.append(obj)

    if len(entries) != 1 or b" result=INTEGER argument=none " not in entries[0]:
        raise ValueError(f"expected exactly one no-argument entry: {entry}")

    # Resolve calls among CC objects before hiding program definitions from the host runtime.
    combined = work / "combined.o"
    evidence.command("combine", [linker, "-r", "-o", combined, *objects],
                     "combine.out", "combine.log")
    program = work / "program.o"
    evidence.command("localize", [objcopy, f"--keep-global-symbol={entry}", combined, program],
                     "localize.out", "localize.log")

    runtime = work / "runtime.o"
    runtime_flags = ("-DCOUNTED_STREAMS",) if args.stream else ()
    evidence.command("runtime", [clang, host.NO_DEFAULT_CONFIG, *host.CFLAGS, *runtime_flags,
                                  "-c", runtime_source, "-o", runtime],
                     "runtime.out", "runtime.log", clang_environment)
    image = work / "image"
    evidence.command("link", [clang, host.NO_DEFAULT_CONFIG, f"--ld-path={linker}", "-v", "-no-pie",
                              "-Wl,-z,noexecstack", "-o", image, program, runtime],
                     "link.out", "link.log", clang_environment)
    return image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--output", type=Path, required=True)
    parser.add_argument("--clang", default=os.environ.get("CLANG", "clang"))
    parser.add_argument("--assembly-limit", type=int, default=ASSEMBLY_LIMIT,
                        help="capacity in bytes of each CC assembly output stream")
    parser.add_argument("--stream", action="store_true",
                        help="use stream_main and map its counted streams to Linux stdio")
    parser.add_argument("-I", dest="includes", action="append", default=[], type=Path,
                        help="append a directory to the header search path")
    parser.add_argument("sources", type=Path, nargs="+")
    args = parser.parse_args()
    if not 0 <= args.assembly_limit <= ASSEMBLY_LIMIT:
        parser.error(f"--assembly-limit must be between 0 and {ASSEMBLY_LIMIT}")

    try:
        if platform.system() != "Linux" or platform.machine() != "x86_64":
            raise ValueError("AMD64 Linux is required")
        args.output = args.output.absolute()
        args.output.parent.mkdir(parents=True, exist_ok=True)
        # Resolve symlinks before ".." and keep the final name for publication checks.
        args.output = args.output.parent.resolve(strict=True) / args.output.name
        for source in args.sources:
            try:
                if args.output.samefile(source):
                    raise ValueError(f"output aliases input source: {source}")
            except (FileNotFoundError, NotADirectoryError):
                pass
        work = Path(tempfile.mkdtemp(prefix=f".{args.output.name}.", dir=args.output.parent))
        print(work, flush=True)
        evidence = Evidence(work, args.output)
        try:
            image = build(args, evidence)
        except (OSError, ValueError) as exc:
            evidence.finish(str(exc))
            raise
        evidence.publish(image, args.output)
    except (OSError, ValueError) as exc:
        print(f"linux.py: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
