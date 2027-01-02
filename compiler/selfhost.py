"""Build and audit the production compiler using production CC on AMD64 Linux.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
import argparse
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from time import perf_counter_ns

import host
import linux


HERE = Path(__file__).resolve().parent
ROOT = HERE / "selfhost.c"
ADAPTER = HERE.parent / "experiments/ld/bootstrap_host.c"
HOST_FLAGS = (host.NO_DEFAULT_CONFIG, *host.CFLAGS)
ENVIRONMENT = {"PATH": os.defpath, "LC_ALL": "C", "TZ": "UTC"}
OUTPUT_LIMIT = "2097152"
LOG_LIMIT = "262144"
WITNESS_ROOT = (b"#pragma megados role program\n"
                b'#include "value.h"\n#include "value.h"\n'
                b"long stream_main(void) { return VALUE; }\n")
WITNESS_HEADER = b"#ifndef VALUE_H\n#define VALUE_H 1\n#define VALUE %s\n#endif\n"
SEED_LIMITS = ("-DCC_HOST_SPACE=4194304", "-DCC_HOST_OUTPUT=" + OUTPUT_LIMIT,
               "-DCC_HOST_LOG=" + LOG_LIMIT, "-DCC_HOST_FUNCTIONS=256",
               "-DCC_HOST_NODES=1024", "-DCC_HOST_DEPTH=24", "-DCC_HOST_OBJECTS=128",
               "-DCC_HOST_STORAGE=8388608")


def file_identity(path):
    return {"path": str(path), **linux.identity(path.read_bytes())}


class Audit(linux.Evidence):
    def __init__(self, work, output, action, started=None):
        self.started = started if started is not None else perf_counter_ns()
        self.destination = output
        super().__init__(work, output)
        self.report = {"action": action, "output": str(output), "status": "failed",
                       "subprocess_environment": ENVIRONMENT, "stages": [],
                       "tools": {}, "driver": [file_identity(path) for path in
                                               (Path(__file__), Path(linux.__file__),
                                                Path(host.__file__))]}
        python = Path(sys.executable).resolve()
        self.report["tools"]["python"] = {**file_identity(python), "version": sys.version}
        self.producers = {}

    def command(self, stage, args, output, diagnostics, source=None,
                environment=None, inputs=(), outputs=(), expected=0):
        record = {"stage": stage, "argv": list(map(str, args)), "cwd": str(self.work),
                  "inputs": list(map(str, inputs)), "outputs": [output, diagnostics, *outputs],
                  "stdout": output, "stderr": diagnostics, "expected_returncode": expected,
                  "returncode": None}
        self.report["stages"].append(record)
        for name in record["outputs"]:
            self.producers[name] = stage
        started = perf_counter_ns()
        input_option = {"stdin": subprocess.DEVNULL} if source is None else {"input": source}
        # The parent tool helper calls this for version probes as well.
        try:
            with (self.work / output).open("wb") as stream, (self.work / diagnostics).open("wb") as log:
                result = subprocess.run(args, cwd=self.work, env=ENVIRONMENT, stdout=stream,
                                        stderr=log, timeout=120, **input_option)
            record["returncode"] = result.returncode
        except subprocess.TimeoutExpired as exc:
            raise ValueError(f"{stage}: timed out") from exc
        finally:
            record["elapsed_ns"] = perf_counter_ns() - started
        if result.returncode != expected:
            sys.stderr.buffer.write((self.work / diagnostics).read_bytes())
            raise ValueError(f"{stage}: {Path(args[0]).name} exited {result.returncode}, expected {expected}")
        return (self.work / output).read_bytes()

    def protect(self, *paths):
        if self.destination.exists():
            for path in paths:
                if path and path.exists() and path.samefile(self.destination):
                    raise ValueError(f"publication aliases an input: {path}")

    def tool(self, key, name, version_prefix, arguments=("--version",)):
        selected = shutil.which(name)
        if selected:
            self.protect(Path(selected), Path(selected).resolve(strict=True))
        tool = super().tool(key, name, version_prefix, arguments)
        self.report["tools"][key].update(linux.identity(tool.read_bytes()))
        return tool

    def write(self, name, data, stage, inputs):
        started = perf_counter_ns()
        (self.work / name).write_bytes(data)
        self.producers[name] = stage
        self.report["stages"].append({"stage": stage, "inputs": list(map(str, inputs)),
                                       "outputs": [name], "returncode": 0,
                                       "elapsed_ns": perf_counter_ns() - started})
        return self.work / name

    def write_report(self):
        stages = self.report["stages"]
        if stages and stages[-1]["stage"] == "publish":
            status = stages[-1]["returncode"]
            self.report["status"] = {None: "ready", 0: "published", 1: "failed"}[status]
        self.report["elapsed_ns"] = perf_counter_ns() - self.started
        super().write_report()

    def finish(self, error=None):
        self.report["error"] = error
        self.report["artifacts"] = {
            path.name: {**linux.identity(path.read_bytes()), "producer": self.producers[path.name]}
            for path in sorted(self.work.iterdir()) if path.name in self.producers
        }
        self.write_report()


def dependencies(depfile):
    # Clang's make rule quotes spaces, # and $ in paths. -MT supplies a
    # single target so the rest of the rule is only the dependency inventory.
    rule = depfile.read_bytes().replace(b"\\\n", b" ")
    target, separator, names = rule.partition(b":")
    if not separator or target != depfile.stem.encode() + b".o":
        raise ValueError(f"invalid Clang dependency rule in {depfile.name}")
    if re.search(rb"[\t\r\n]|\\(?![ #])", names.rstrip(b"\n")):
        raise ValueError(f"ambiguous Clang dependency path in {depfile.name}")
    words = re.findall(rb"(?:\\[ #]|[^\s])+", names)
    paths = [Path(os.fsdecode(re.sub(rb"\\([ #\\])", rb"\1", word).replace(b"$$", b"$")))
             for word in words]
    return [file_identity(depfile.parent / path) for path in paths]


def clang_object(audit, clang, label, source, name, flags=()):
    # Clang's Make output normalizes a literal backslash to a slash and
    # emits literal tabs. Reject ambiguous checkout paths before compiling.
    if any(c in os.fspath(source) for c in "\\\t\r\n"):
        raise ValueError(f"ambiguous Clang dependency path: {source!r}")
    object_name, dep_name = name + ".o", name + ".d"
    audit.command(f"compile {label}", [clang, *HOST_FLAGS, *flags, "-H", "-fshow-skipped-includes",
                                      "-MD", "-MF", dep_name,
                                      "-MT", object_name, "-c", source, "-o", object_name],
                  name + ".clang.out", name + ".clang.log", inputs=[source],
                  outputs=[object_name, dep_name])
    # -H preserves literal backslashes in included names even when -MD
    # would identify a different file at a slash-normalized path.
    for line in (audit.work / (name + ".clang.log")).read_bytes().split(b"\n"):
        if re.match(rb"^\.+ .*?[\\\t\r]", line):
            raise ValueError(f"ambiguous Clang dependency path: {line!r}")
    inventory = dependencies(audit.work / dep_name)
    audit.report["stages"][-1]["dependencies"] = inventory
    audit.protect(*(Path(row["path"]) for row in inventory))
    return audit.work / object_name


def link(audit, clang, linker, label, name, *objects):
    trace = audit.command(f"link {label}", [clang, host.NO_DEFAULT_CONFIG, f"--ld-path={linker}",
                                           "-v", "-no-pie", "-Wl,-z,noexecstack,-t,-t", "-o", name,
                                           *(obj.name for obj in objects)],
                          name + ".link.out", name + ".link.log", inputs=objects,
                          outputs=[name])
    # A second GNU ld trace flag includes each selected archive member
    # as (archive)member. Record both identities alongside the raw trace.
    inputs = []
    audit.report["stages"][-1]["linker_inputs"] = inputs
    for i, line in enumerate(trace.splitlines()):
        selected = re.fullmatch(rb"\((.+)\)(.+)", line)
        path = audit.work / os.fsdecode(selected[1] if selected else line)
        audit.protect(path)
        row = file_identity(path)
        if selected:
            if "ar" not in audit.report["tools"]:
                audit.tool("ar", "ar", b"GNU ar")
            ar = audit.report["tools"]["ar"]["path"]
            member = os.fsdecode(selected[2])
            stem = f"{name}.member-{i}"
            listing = audit.command(f"list {label} archive members {i}", [ar, "t", path],
                                    stem + ".list", stem + ".list.log", inputs=[path])
            if listing.splitlines().count(selected[2]) != 1:
                raise ValueError(f"ambiguous archive member: {member}")
            contents = audit.command(f"read {label} archive member {i}", [ar, "pP", path, member],
                                     stem + ".o", stem + ".log", inputs=[path])
            row["member"] = {"name": member, **linux.identity(contents)}
        inputs.append(row)
    return audit.work / name


def compiler_input(audit, original, name):
    original = original.resolve(strict=True)
    if not original.is_file() or not os.access(original, os.X_OK):
        raise ValueError(f"compiler is not an executable file: {original}")
    data = original.read_bytes()
    audit.report["input_compiler"] = {"path": str(original), **linux.identity(data)}
    path = audit.write(name, data, f"import {name}", [original])
    path.chmod(0o700)
    return path


def check_translation(audit, label, source_bytes, raw, translation):
    diagnostics = (audit.work / (label + ".cc.log")).read_bytes()
    translation["requirements"] = linux.translation_requirements(
        source_bytes, raw, diagnostics)
    translation["requirements"]["diagnostic_bytes"] = len(diagnostics)
    entries = [line for line in diagnostics.splitlines() if line.startswith(b"function stream_main ")]
    if len(entries) != 1 or b" result=INTEGER argument=none " not in entries[0]:
        raise ValueError("expected one no-argument integer stream_main")


def translate_compiler(args, audit, clang, linker):
    work = audit.work
    if args.seed:
        seed = compiler_input(audit, args.seed, "seed")
    else:
        seed_object = clang_object(audit, clang, "seed", host.ENTRY, "seed", SEED_LIMITS)
        seed = link(audit, clang, linker, "seed", "seed", seed_object)
    audit.report["translation"] = {"source": str(ROOT), "snapshot": "compiler.source",
                                   "header_capture": "compiler.headers",
                                   "translator": file_identity(seed)}
    try:
        raw = audit.command(
            "translate compiler",
            [seed, OUTPUT_LIMIT, LOG_LIMIT, "--source", ROOT, "--snapshot", "compiler.source",
             "--header-evidence", "compiler.headers", "--protect-output", args.output],
            "compiler.raw.s", "compiler.cc.log", inputs=[seed, ROOT],
            outputs=["compiler.source", "compiler.headers"],
        )
    finally:
        audit.report["translation"]["headers"] = linux.acquired_headers(work / "compiler.headers")
    source_bytes = (work / "compiler.source").stat().st_size
    source_bytes += sum(header["bytes"] for header in audit.report["translation"]["headers"])
    check_translation(audit, "compiler", source_bytes, raw, audit.report["translation"])
    return raw


def read_unframed(path):
    path = path.resolve(strict=True)
    if not path.is_file():
        raise ValueError(f"not a regular source file: {path}")
    data = path.read_bytes()
    if b"\x1e" in data:
        raise ValueError(f"source contains the frame separator: {path}")
    return data


def translate_counted(audit, candidate, source, supplied_headers, label, translation, expected=0):
    source = source.absolute()
    root = read_unframed(source)
    headers = []
    frame = bytearray(root + b"\x1eH\n")
    for key, filename in supplied_headers:
        path = Path(filename).absolute()
        name = os.fsencode(key)
        if b"\n" in name or b"\x1e" in name:
            raise ValueError(f"header key contains a framing byte: {key!r}")
        data = read_unframed(path)
        frame.extend(name + b"\n")
        headers.append({"name": key, "path": str(path), "offset": len(frame),
                        **linux.identity(data)})
        frame.extend(data + b"\x1e")
    source_bytes = len(root) + sum(header["bytes"] for header in headers)
    translation.update(source=str(source), root=linux.identity(root),
                       frame=label + ".frame", headers=headers,
                       original_source_bytes=source_bytes, framing_bytes=len(frame) - source_bytes)
    framed = audit.write(label + ".frame", frame, f"frame {label} input",
                         [source, *(header["path"] for header in headers)])
    translator = file_identity(candidate)
    try:
        raw = audit.command(f"translate {label}", [candidate, OUTPUT_LIMIT, LOG_LIMIT],
                            label + ".raw.s", label + ".cc.log", source=frame,
                            inputs=[candidate, framed], expected=expected)
    finally:
        audit.report["stages"][-1]["translator"] = translator
    if expected == 0:
        check_translation(audit, label, len(frame), raw, translation)
    return raw


def compile_program(audit, candidate, source, supplied_headers, label="program", expected=0):
    translation = {}
    if label == "program":
        audit.report["translation"] = translation
    else:
        audit.report["qualification"]["translations"][label] = translation
    return translate_counted(audit, candidate, source, supplied_headers, label, translation, expected)


def measure_elf(audit, path):
    if "size" not in audit.report["tools"]:
        audit.tool("size", "size", b"GNU size")
    size = audit.report["tools"]["size"]["path"]
    listing = audit.command(f"measure {path.name}", [size, "-A", "-d", path.name],
                            path.name + ".size", path.name + ".size.log", inputs=[path])
    sections = {name.decode("ascii"): int(count) for name, count in
                re.findall(rb"(?m)^(\.\S+)\s+(\d+)\s+\d+$", listing)}
    if not sections.get(".text"):
        raise ValueError(f"missing executable section in {path.name}")
    row = {"bytes": path.stat().st_size, "sections": sections}
    audit.report.setdefault("elf_files", {})[path.name] = row
    return row


def assemble_and_link(audit, clang, assembler, linker, label, raw, system=None, image="image"):
    work = audit.work
    elf = audit.write(label + ".elf.s", linux.elf_assembly(raw), f"adapt {label} assembly",
                      [work / (label + ".raw.s")])
    object_name = label + ".o"
    audit.command(f"assemble {label}", [assembler, "--64", "-o", object_name, elf],
                  label + ".as.out", label + ".as.log", inputs=[elf], outputs=[object_name])
    if system is None:
        system = clang_object(audit, clang, "stream adapter", ADAPTER, "system")
    executable = link(audit, clang, linker, label, image, work / object_name, system)
    obj = measure_elf(audit, work / object_name)
    linked = measure_elf(audit, executable)
    if label in ("compiler", "program"):
        translation = audit.report["translation"]
    else:
        translation = audit.report["qualification"]["translations"][label]
    sections = obj["sections"]
    translation["requirements"].update(
        object_bytes=obj["bytes"], image_bytes=linked["bytes"],
        text_bytes=sections[".text"], rodata_bytes=sections.get(".rodata", 0),
        data_bytes=sections.get(".data", 0), bss_bytes=sections.get(".bss", 0))
    return executable


def qualify_compiler(audit, clang, assembler, linker, system, candidate):
    work = audit.work
    started = perf_counter_ns()
    checks = {"status": "failed", "translator": file_identity(candidate), "translations": {}}
    audit.report["qualification"] = checks
    root = audit.write("witness.c", WITNESS_ROOT, "write qualification root", [Path(__file__)])
    witness = work / "witness"

    def translate(label, value, expected=0):
        header = audit.write(label + ".h", WITNESS_HEADER % value,
                             f"write {label} header", [Path(__file__)])
        return compile_program(audit, candidate, root, [("value.h", header)], label, expected)

    def execute(label, answer):
        image = file_identity(witness)
        try:
            output = audit.command(f"run {label}", [witness, "0", "0"],
                                   label + ".run.out", label + ".run.log",
                                   inputs=[witness], expected=answer)
        finally:
            audit.report["stages"][-1]["executable"] = image
        if output or (work / (label + ".run.log")).stat().st_size:
            raise ValueError(f"{label}: unexpected witness stream output")

    def publish_witness(label, value, answer):
        raw = translate(label, value)
        image = assemble_and_link(audit, clang, assembler, linker, label, raw, system, label + ".elf")
        publishing = perf_counter_ns()
        pending = work / "witness.pending"
        shutil.copy2(image, pending)
        linux.publish_image(pending, witness)
        stage = f"publish {label}"
        audit.producers[witness.name] = stage
        audit.report["stages"].append({"stage": stage, "inputs": [str(image)],
                                       "outputs": [witness.name], "returncode": 0,
                                       "elapsed_ns": perf_counter_ns() - publishing})
        execute(label, answer)
        return image

    publish_witness("witness-41", b"41", 41)
    edited = publish_witness("witness-42", b"42", 42)
    saved = witness.read_bytes()
    inode = witness.stat().st_ino
    raw = translate("witness-malformed", b")", expected=1)
    if raw or not (work / "witness-malformed.cc.log").read_bytes().startswith(b"header value.h "):
        raise ValueError("malformed qualification header did not produce a source diagnostic")
    if witness.stat().st_ino != inode or witness.read_bytes() != saved:
        raise ValueError("malformed qualification changed the previous 42 image")
    execute("witness-preserved", 42)
    retry = publish_witness("witness-restored", b"42", 42)
    reproduced = []
    for suffix in (".h", ".frame", ".raw.s", ".elf.s", ".o", ".elf"):
        original = edited.with_suffix(suffix)
        restored = retry.with_suffix(suffix)
        if original.read_bytes() != restored.read_bytes():
            raise ValueError(f"qualification retry changed {original.name}")
        reproduced.append({"original": original.name, "restored": restored.name})
    checks.update(status="passed", reproduced=reproduced, elapsed_ns=perf_counter_ns() - started)


def fixed_tools(audit, clang_name):
    clang = audit.tool("clang", clang_name, b"clang version", (host.NO_DEFAULT_CONFIG, "--version"))
    assembler = audit.tool("as", "as", b"GNU assembler")
    linker = audit.tool("ld", "ld", b"GNU ld")
    return clang, assembler, linker


def publish_executable(audit, image):
    pending = audit.work / "publish.pending"
    shutil.copy2(image, pending)
    audit.report["publication"] = {"image": image.name, "destination": str(audit.destination)}
    audit.publish(pending, audit.destination)


def main():
    started = perf_counter_ns()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    build = commands.add_parser("build", help="translate the ordinary compiler with a named seed")
    build.add_argument("--seed", type=Path, help="use an existing named-source production CC")
    compile_command = commands.add_parser("compile", help="translate framed input through counted CC")
    compile_command.add_argument("--compiler", required=True, type=Path)
    compile_command.add_argument("--header", action="append", nargs=2, metavar=("KEY", "FILE"),
                                 default=[], help="supply an original header under its include key")
    compile_command.add_argument("source", type=Path)
    for command in (build, compile_command):
        command.add_argument("--clang", default=os.environ.get("CLANG", "clang"))
        command.add_argument("-o", "--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        if platform.system() != "Linux" or platform.machine() != "x86_64":
            raise ValueError("AMD64 Linux is required")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output = args.output.parent.resolve(strict=True) / args.output.name
        work = Path(tempfile.mkdtemp(prefix=f".{args.output.name}.", dir=args.output.parent))
        print(work, flush=True)
        audit = Audit(work, args.output, args.action, started)
        try:
            if args.action == "build":
                inputs = [ROOT, host.ENTRY, args.seed]
            else:
                inputs = [args.compiler, args.source, *(Path(file) for _, file in args.header)]
            audit.protect(ADAPTER, *inputs, Path(sys.executable),
                          *(Path(row["path"]) for row in audit.report["driver"]))
            clang, assembler, linker = fixed_tools(audit, args.clang)
            if args.action == "build":
                label, raw = "compiler", translate_compiler(args, audit, clang, linker)
            else:
                candidate = compiler_input(audit, args.compiler, "candidate")
                label = "program"
                raw = compile_program(audit, candidate, args.source, args.header)
            image = assemble_and_link(audit, clang, assembler, linker, label, raw)
            if args.action == "build":
                qualify_compiler(audit, clang, assembler, linker, work / "system.o", image)
            publish_executable(audit, image)
        except (OSError, ValueError) as exc:
            audit.finish(str(exc))
            raise
    except (OSError, ValueError) as exc:
        print(f"selfhost.py: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
