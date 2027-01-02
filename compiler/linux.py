"""Build an AMD64 Linux program from named C sources with production CC.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from time import perf_counter_ns

import host


HERE = Path(__file__).resolve().parent
DEFAULT_ASSEMBLY_LIMIT = 32768
DEFAULT_DIAGNOSTIC_LIMIT = 8192
HOST_ASSEMBLY_LIMIT = 524288
HOST_DIAGNOSTIC_LIMIT = 65536
HOST_FUNCTIONS = 32
HOST_FUNCTION_LIMIT = 256
HOST_NODES = 1024
HOST_DEPTH = 24
HOST_OBJECTS = 32
HOST_OBJECT_LIMIT = 64
HOST_STORAGE = 786432
HOST_WORKSPACE = 1048576
HOST_WORKSPACE_LIMIT = 16777216
CFLAGS = (host.NO_DEFAULT_CONFIG, *host.CFLAGS)
COMPILER_ENVIRONMENT_VARIABLES = (
    "CPATH", "C_INCLUDE_PATH", "CPLUS_INCLUDE_PATH", "OBJC_INCLUDE_PATH",
    "CCC_OVERRIDE_OPTIONS",
)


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
        device, inode, source_offset, size, path = records[at:boundary].split(b" ", 4)
        start = boundary + 1
        end = start + int(size)
        if end > len(records):
            break
        headers.append({"path": os.fsdecode(path), "device": int(device), "inode": int(inode),
                        "source_offset": int(source_offset), "input": capture.name,
                        "offset": start, **identity(records[start:end])})
        at = end
    return headers


class Evidence:
    def __init__(self, work, output):
        self.work = work
        self.report = {"output": str(output), "tools": {}, "support_sources": {},
                       "translations": [], "stages": []}

    def tool(self, key, name, version_prefix, arguments=("--version",), environment=None):
        path = shutil.which(name)
        if path is None:
            raise ValueError(f"tool not found: {name}")
        path = Path(path).absolute()
        version = self.command(f"identify {key}", [path, *arguments],
                               f"{key}.version", f"{key}.version.log",
                               environment=environment)
        if version_prefix not in version.partition(b"\n")[0]:
            raise ValueError(f"expected {version_prefix.decode()} from {path}")
        self.report["tools"][key] = {"path": str(path), "realpath": str(path.resolve()),
                                     "version": version.decode(errors="replace").strip(),
                                     "bytes": path.resolve().stat().st_size}
        return path

    def command(self, stage, args, output, diagnostics, source=None, cwd=None,
                environment=None):
        started = perf_counter_ns()
        options = {"capture_output": True, "cwd": cwd, "env": environment}
        if source is None:
            options["stdin"] = subprocess.DEVNULL
        else:
            options["input"] = source
        result = subprocess.run(args, **options)
        record = {"stage": stage, "argv": list(map(str, args)),
                  "elapsed_ns": perf_counter_ns() - started,
                  "returncode": result.returncode, "stdout": output, "stderr": diagnostics}
        if cwd is not None:
            record["cwd"] = str(cwd)
        self.report["stages"].append(record)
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

    def publish(self, image, destination, executable=True):
        stage = {"stage": "publish", "source": str(image), "destination": str(destination),
                 "returncode": None, "elapsed_ns": None}
        self.report["stages"].append(stage)
        # Record the linked candidate before moving it out of the evidence directory.
        self.finish()
        started = perf_counter_ns()
        try:
            if executable:
                publish_image(image, destination)
            else:
                publish_output(image, destination)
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
    raw = raw.replace(b".section .rdata\n", b".section .rodata\n")
    raw = raw.replace(b"\n.bss\n", b"\n.bss\n.balign 8\n", 1)
    raw = raw.replace(b"\n.data\n", b"\n.data\n.balign 8\n", 1)
    return raw + b'.section .note.GNU-stack,"",@progbits\n'


def translation_requirements(expected_source_bytes, assembly, diagnostics):
    """Extract CC's bounded per-translation charges from its own evidence."""
    match = re.search(rb"source=(\d+) assembly=(\d+) peak_nodes=(\d+)\r\ncompiled\r\n$",
                      diagnostics)
    if not match:
        raise ValueError("missing compiler requirements")
    source_bytes, assembly_bytes, peak_nodes = map(int, match.groups())
    if source_bytes != expected_source_bytes or assembly_bytes != len(assembly):
        raise ValueError("compiler requirements disagree with streams")
    return {"source_bytes": source_bytes, "assembly_bytes": assembly_bytes,
            "workspace_bytes": source_bytes + assembly_bytes,
            "peak_nodes": peak_nodes,
            "objects": len(re.findall(rb"(?m)^\.B[0-9]+:$", assembly)),
            "functions": len(re.findall(rb"(?m)^function ", diagnostics))}


def compiler_sources(evidence, clang, flags, source, environment):
    """Ask the selected compiler for the exact hosted include closure."""
    directory = source.parent.resolve(strict=True)
    source = source.resolve(strict=True)
    try:
        entry = source.relative_to(directory)
    except ValueError as exc:
        raise ValueError("compiler source is outside its directory") from exc
    dependencies = evidence.command("identify compiler sources",
                                    [clang, *flags, "-M", entry],
                                    "compiler.sources", "compiler.sources.log",
                                    cwd=directory, environment=environment)
    rule = dependencies.replace(b"\\\n", b" ")
    target, separator, names = rule.partition(b":")
    if not separator or target.strip() != b"cc.o":
        raise ValueError("missing compiler source dependencies")
    paths = []
    for encoded in names.split():
        try:
            name = encoded.decode("ascii")
        except UnicodeDecodeError as exc:
            raise ValueError("unsafe compiler source dependency") from exc
        relative = Path(name)
        if (relative.is_absolute() or not re.fullmatch(r"(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+",
                                                       name)
                or ".." in relative.parts):
            raise ValueError(f"unsafe compiler source dependency: {name}")
        try:
            path = (directory / relative).resolve(strict=True)
            path.relative_to(directory)
        except (FileNotFoundError, ValueError) as exc:
            raise ValueError(f"invalid compiler source dependency: {name}") from exc
        if not path.is_file() or path in paths:
            raise ValueError(f"invalid compiler source dependency: {name}")
        paths.append(path)
    if source not in paths or paths[0] != source:
        raise ValueError("invalid compiler source dependencies")
    return paths


def compiler_environment():
    """Keep repository includes independent of ambient compiler search paths."""
    environment = os.environ.copy()
    for variable in COMPILER_ENVIRONMENT_VARIABLES:
        environment.pop(variable, None)
    return environment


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


def publish_output(source, destination):
    try:
        mode = destination.lstat().st_mode
    except FileNotFoundError:
        pass
    else:
        if not stat.S_ISREG(mode):
            raise ValueError(f"output is not a regular file: {destination}")
    os.replace(source, destination)


def build(args, evidence):
    work = evidence.work
    environment = compiler_environment()
    evidence.report["compiler_environment"] = {"unset": list(COMPILER_ENVIRONMENT_VARIABLES)}
    clang = evidence.tool("clang", args.clang, b"clang version",
                          (host.NO_DEFAULT_CONFIG, "--version"), environment)
    assembler = evidence.tool("as", "as", b"GNU assembler")
    linker = evidence.tool("ld", "ld", b"GNU ld")
    objcopy = evidence.tool("objcopy", "objcopy", b"GNU objcopy")
    cc_source = HERE / "cc.c"
    runtime_source = HERE / "linux_runtime.c"
    evidence.report["compiler_limits"] = {
        "workspace_bytes": args.workspace_limit,
        "assembly_bytes": HOST_ASSEMBLY_LIMIT,
        "diagnostic_bytes": HOST_DIAGNOSTIC_LIMIT,
        "signature_rows": args.function_limit,
        "usable_signatures": args.function_limit - 1,
        "node_rows_per_function": args.node_limit,
        "usable_nodes_per_function": args.node_limit - 1,
        "nesting": HOST_DEPTH,
        "object_rows": args.object_limit,
        "static_storage_bytes": HOST_STORAGE,
        "stored_source_offset_bits": 64,
    }

    compiler = work / "CC"
    hosted = ["-DCC_HOSTED", f"-DCC_HOST_SPACE={args.workspace_limit}",
              f"-DCC_HOST_OUTPUT={HOST_ASSEMBLY_LIMIT}",
              f"-DCC_HOST_LOG={HOST_DIAGNOSTIC_LIMIT}",
              f"-DCC_HOST_FUNCTIONS={args.function_limit}",
              f"-DCC_HOST_NODES={args.node_limit}", f"-DCC_HOST_DEPTH={HOST_DEPTH}",
              f"-DCC_HOST_OBJECTS={args.object_limit}", f"-DCC_HOST_STORAGE={HOST_STORAGE}"]
    support = [*compiler_sources(evidence, clang, [*CFLAGS, *hosted], cc_source, environment),
               *host.SUPPORT, runtime_source]
    evidence.report["support_sources"] = {
        str(path): identity(path.read_bytes()) for path in dict.fromkeys(support)
    }
    evidence.command("bootstrap", [clang, *CFLAGS, *hosted, host.ENTRY, "-o", compiler],
                     "bootstrap.out", "bootstrap.log", environment=environment)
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
            mode = ["--preprocess"] if args.preprocess else []
            raw = evidence.command(f"translate {index}",
                                   [compiler, str(args.assembly_limit), str(args.diagnostic_limit), *mode, "--source", source,
                                    "--snapshot", work / snapshot, "--header-evidence", capture,
                                    "--protect-output", args.output, *search], f"{index}.s", f"{index}.cc.log")
        finally:
            translation["headers"] = acquired_headers(capture)
        diagnostics = (work / f"{index}.cc.log").read_bytes()
        source_bytes = (work / snapshot).stat().st_size
        source_bytes += sum(header["bytes"] for header in translation["headers"])
        translation["requirements"] = translation_requirements(source_bytes, raw, diagnostics)
        if args.preprocess:
            translation["preprocessing"] = {
                "file_rows": 1 + len(translation["headers"]),
                "source_bytes": source_bytes,
                "output_bytes": len(raw),
                "workspace_peak_bytes": source_bytes + len(raw),
            }
        entries.extend(line for line in diagnostics.splitlines()
                       if line.startswith(entry_prefix))
        if args.preprocess:
            continue
        adapted = work / f"{index}.elf.s"
        adapted.write_bytes(elf_assembly(raw))
        obj = work / f"{index}.o"
        evidence.command(f"assemble {index}", [assembler, "--64", "-o", obj, adapted],
                         f"{index}.as.out", f"{index}.as.log")
        objects.append(obj)

    if args.preprocess:
        return work / "0.s"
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
    evidence.command("runtime", [clang, *CFLAGS, *runtime_flags, "-c", runtime_source, "-o", runtime],
                     "runtime.out", "runtime.log", environment=environment)
    image = work / "image"
    evidence.command("link", [clang, "--no-default-config", f"--ld-path={linker}", "-v",
                              "-no-pie", "-Wl,-z,noexecstack", "-o", image, program, runtime],
                     "link.out", "link.log", environment=environment)
    return image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--output", type=Path, required=True)
    parser.add_argument("--clang", default=os.environ.get("CLANG", "clang"))
    parser.add_argument("--workspace-limit", type=int, default=HOST_WORKSPACE,
                        help="compiled capacity for source plus staged assembly")
    parser.add_argument("--assembly-limit", type=int,
                        help="capacity in bytes of each CC assembly output stream")
    parser.add_argument("--diagnostic-limit", type=int, default=DEFAULT_DIAGNOSTIC_LIMIT,
                        help="capacity in bytes of each CC diagnostic output stream")
    parser.add_argument("--node-limit", type=int, default=HOST_NODES,
                        help="compiled IR rows available to each function")
    parser.add_argument("--function-limit", type=int, default=HOST_FUNCTIONS,
                        help="compiled signature rows available to a translation")
    parser.add_argument("--object-limit", type=int, default=HOST_OBJECTS,
                        help="compiled static-object rows available to a translation")
    parser.add_argument("--stream", action="store_true",
                        help="use stream_main and map its counted streams to Linux stdio")
    parser.add_argument("-E", "--preprocess", action="store_true",
                        help="write normalized active preprocessing tokens without compiling")
    parser.add_argument("-I", dest="includes", action="append", default=[], type=Path,
                        help="append a directory to the header search path")
    parser.add_argument("sources", type=Path, nargs="+")
    args = parser.parse_args()
    if args.preprocess and (args.stream or len(args.sources) != 1):
        parser.error("-E requires exactly one source and cannot be combined with --stream")
    if args.assembly_limit is None:
        args.assembly_limit = HOST_ASSEMBLY_LIMIT if args.preprocess else DEFAULT_ASSEMBLY_LIMIT
    if not 1 <= args.workspace_limit <= HOST_WORKSPACE_LIMIT:
        parser.error(f"--workspace-limit must be between 1 and {HOST_WORKSPACE_LIMIT}")
    if not 0 <= args.assembly_limit <= HOST_ASSEMBLY_LIMIT:
        parser.error(f"--assembly-limit must be between 0 and {HOST_ASSEMBLY_LIMIT}")
    if not 0 <= args.diagnostic_limit <= HOST_DIAGNOSTIC_LIMIT:
        parser.error(f"--diagnostic-limit must be between 0 and {HOST_DIAGNOSTIC_LIMIT}")
    if not 2 <= args.node_limit <= HOST_NODES:
        parser.error(f"--node-limit must be between 2 and {HOST_NODES}")
    if not 2 <= args.function_limit <= HOST_FUNCTION_LIMIT:
        parser.error(f"--function-limit must be between 2 and {HOST_FUNCTION_LIMIT}")
    if not 1 <= args.object_limit <= HOST_OBJECT_LIMIT:
        parser.error(f"--object-limit must be between 1 and {HOST_OBJECT_LIMIT}")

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
        evidence.report["mode"] = "preprocess" if args.preprocess else "compile"
        try:
            image = build(args, evidence)
        except (OSError, ValueError) as exc:
            evidence.finish(str(exc))
            raise
        evidence.publish(image, args.output, executable=not args.preprocess)
    except (OSError, ValueError) as exc:
        print(f"linux.py: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
