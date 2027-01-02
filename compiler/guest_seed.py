"""Cross-build the production compiler as a separate Mega-DOS seed image.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
import argparse
import importlib
import json
import os
from pathlib import Path
import platform
import re
from struct import unpack_from
import subprocess
import sys
import tempfile
from time import perf_counter_ns

import linux
import selfhost


HERE = Path(__file__).resolve().parent
ROLE = b".role program\n"
STACK = 262144
STACK_DIRECTIVE = f".stack {STACK}\n".encode("ascii")
MANIFEST = HERE / "guest-sources.txt"
REBUILD_MANIFEST = HERE / "rebuild-sources.txt"
STREAM = HERE / "guest_stream.s"
CORE_REVISION = "72b5b7b2ce191a27493be4907e4fa178615af94f"
SOURCE_KEY = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_][A-Za-z0-9_.-]*)*")
ABI_RECORD = b'MD0-SYSV-LP64-NR'
ABI_ASSEMBLY = b'\n.section .mdabi,"yn"\n.ascii "' + ABI_RECORD + b'"\n'


def source_manifest(directory):
    """Resolve the exact regular-file closure admitted to the counted compiler."""
    data = MANIFEST.read_bytes()
    names = data.decode("ascii").splitlines()
    if (len(names) != 31 or names[:2] != ["guest.c", "cc.c"]
            or len(set(names)) != len(names)
            or any(len(name) > 63 or not SOURCE_KEY.fullmatch(name) for name in names)):
        raise ValueError(f"invalid guest source manifest: {MANIFEST}")
    root = Path(directory).resolve(strict=True)
    paths = []
    for name in names:
        path = root / name
        try:
            resolved = path.resolve(strict=True)
        except FileNotFoundError as exc:
            raise ValueError(f"missing guest source: {path}") from exc
        if resolved != path or not path.is_file():
            raise ValueError(f"invalid guest source: {path}")
        paths.append(path)
    return names, paths


def linux_repeat_input(compiler, report_path, source_dir):
    """Admit only a published Linux fixed point from the current source closure."""
    compiler = Path(compiler).resolve(strict=True)
    report_path = Path(report_path).resolve(strict=True)
    if not compiler.is_file() or not os.access(compiler, os.X_OK) or not report_path.is_file():
        raise ValueError("Linux repeat compiler and report must be regular files")
    image = compiler.read_bytes()
    image_id = linux.identity(image)
    report_bytes = report_path.read_bytes()
    try:
        report = json.loads(report_bytes)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("invalid Linux repeat report") from exc
    qualification = report.get("qualification", {})
    publication = report.get("publication", {})
    expected_reproduced = [
        {"original": "witness-42" + suffix, "restored": "witness-restored" + suffix}
        for suffix in (".h", ".frame", ".raw.s", ".elf.s", ".o", ".elf")]
    identities = (report.get("artifacts", {}).get("image", {}),
                  report.get("input_compiler", {}), qualification.get("translator", {}))
    try:
        output = Path(report["output"]).resolve(strict=True)
        destination = Path(publication["destination"]).resolve(strict=True)
    except (KeyError, OSError, TypeError) as exc:
        raise ValueError("Linux repeat report has no published destination") from exc
    if (report.get("action") != "rebuild" or report.get("status") != "published"
            or qualification.get("status") != "passed" or publication.get("image") != "image"
            or output != compiler or destination != compiler
            or any({"bytes": row.get("bytes"), "sha256": row.get("sha256")} != image_id
                   for row in identities)
            or set(qualification.get("translations", {})) != {
                "witness-41", "witness-42", "witness-malformed", "witness-restored"}
            or qualification.get("reproduced") != expected_reproduced):
        raise ValueError("compiler is not the published qualified Linux fixed point")

    source_dir = Path(source_dir).resolve(strict=True)
    manifest = REBUILD_MANIFEST.read_bytes()
    names = manifest.decode("ascii").splitlines()
    manifest_id = linux.identity(manifest)
    if (report.get("source_manifest", {}).get("bytes") != len(manifest)
            or report.get("source_manifest", {}).get("sha256") != manifest_id["sha256"]
            or names[:2] != ["selfhost.c", "cc.c"] or len(names) != 31):
        raise ValueError("Linux repeat source manifest does not match this checkout")
    translation = report.get("translation", {})
    closure = [(names[0], translation.get("root", {}))]
    headers = translation.get("headers", [])
    if not isinstance(headers, list) or [row.get("name") for row in headers] != names[1:]:
        raise ValueError("Linux repeat source closure order does not match this checkout")
    closure.extend(zip(names[1:], headers))
    for name, recorded in closure:
        path = source_dir / name
        try:
            actual = linux.identity(path.read_bytes())
        except OSError as exc:
            raise ValueError(f"missing Linux repeat source {path}") from exc
        if {"bytes": recorded.get("bytes"), "sha256": recorded.get("sha256")} != actual:
            raise ValueError(f"Linux repeat source closure changed at {name}")
    return image, {
        "report": {"path": str(report_path), **linux.identity(report_bytes)},
        "compiler": {"path": str(compiler), **image_id},
        "input_compiler": report["input_compiler"],
        "qualification": qualification,
        "source_manifest": report["source_manifest"],
        "translation": {"root": translation["root"], "headers": headers},
    }


def coff_compiler(source):
    """Remove the single native role record before host COFF assembly."""
    roles = [line for line in source.splitlines(keepends=True) if line.startswith(b".role ")]
    if not source.startswith(ROLE) or roles != [ROLE]:
        raise ValueError("compiler assembly requires exactly one leading program role")
    return source[len(ROLE):]


def coff_stream(source):
    """Validate and remove only the stream adapter role and stack records."""
    lines = source.splitlines(keepends=True)
    roles = [line for line in lines if line.startswith(b".role ")]
    stacks = [line for line in lines if line.startswith(b".stack ")]
    if roles != [ROLE]:
        raise ValueError("stream assembly requires exactly one program role")
    if stacks != [STACK_DIRECTIVE]:
        raise ValueError(f"stream assembly requires exactly one {STACK_DIRECTIVE.decode().strip()}")
    role = source.index(ROLE)
    if source[role + len(ROLE):role + len(ROLE) + len(STACK_DIRECTIVE)] != STACK_DIRECTIVE:
        raise ValueError("stream role and stack records must be adjacent")
    return source[:role] + source[role + len(ROLE) + len(STACK_DIRECTIVE):]


def checkout(path):
    revision = subprocess.check_output(
        ["git", "-C", path, "rev-parse", "HEAD"], text=True).strip()
    dirty = subprocess.check_output(
        ["git", "-C", path, "status", "--porcelain"],
        text=True).splitlines()
    return revision, dirty


def core_api(core):
    core = Path(core).resolve(strict=True)
    revision, dirty = checkout(core)
    if revision != CORE_REVISION or dirty:
        raise ValueError(f"expected clean Core {CORE_REVISION}: {core}")
    sys.path.insert(0, str(core))
    try:
        program = importlib.import_module("tools.build.program")
        ports = importlib.import_module("tools.build.ports")
        native = importlib.import_module("tools.build.x86_native")
        stack = importlib.import_module("hal.tools.x86_stack")
    finally:
        sys.path.pop(0)
    modules = tuple(Path(module.__file__).resolve() for module in (program, ports, native, stack))
    if any(not path.is_relative_to(core) for path in modules):
        raise ValueError("Core writer modules did not resolve beneath the requested checkout")
    start = core / "test/guest/x86_64/start.S"
    if not start.is_file():
        raise ValueError(f"missing Core user entry: {start}")
    return (core, revision, program._image, ports.CPUS["x86_64"],
            ports.check_object, ports.check_program, stack.check_start, modules, start)


def adapt_linked_pe(data, image_factory):
    """Validate the fixed LLD product and wrap its sections for Mega-DOS."""
    if len(data) < 64 or data[:2] != b"MZ":
        raise ValueError("linked compiler is not PE")
    pe, = unpack_from("<I", data, 60)
    if pe + 24 + 240 > len(data) or data[pe:pe+4] != b"PE\0\0":
        raise ValueError("linked compiler has no complete PE32+ header")
    machine, count, timestamp, symbols, symbol_count, optional, flags = unpack_from(
        "<HHIIIHH", data, pe + 4)
    opt = pe + 24
    table = opt + optional
    if (machine != 0x8664 or count != 3 or timestamp or symbols or symbol_count
            or optional != 240 or flags != 0x23
            or table + 40 * count > len(data) or unpack_from("<H", data, opt)[0] != 0x20b):
        raise ValueError("linked compiler has an unsupported COFF header")
    entry, base, section_align, file_align = unpack_from("<I4xQII", data, opt + 16)
    image_size, header_size = unpack_from("<II", data, opt + 56)
    stack = unpack_from("<QQ", data, opt + 72)
    if (base != 0x40000000 or section_align != 4096 or file_align != 512
            or unpack_from("<H", data, opt + 68)[0] != 1
            or stack != (STACK, STACK) or unpack_from("<I", data, opt + 108)[0] != 16
            or any(data[opt+112:table])):
        raise ValueError("linked compiler has unexpected fixed-link metadata")
    allowed = {
        b".text": 0x60000020,
        b".rdata": 0x40000040,
        b".data": 0xc0000040,
        b".bss": 0xc0000080,
    }
    sections = []
    inventory = []
    next_rva = 4096
    next_raw = header_size
    names = []
    for index in range(count):
        row = table + 40 * index
        name = data[row:row+8].rstrip(b"\0")
        extent, rva, raw_size, raw_at = unpack_from("<IIII", data, row + 8)
        characteristics, = unpack_from("<I", data, row + 36)
        names.append(name)
        if (name not in allowed or characteristics != allowed[name] or not extent
                or rva != next_rva or raw_size % 512
                or (raw_size and (raw_at != next_raw or raw_at + raw_size > len(data)))
                or (not raw_size and raw_at)
                or any(data[row + 24:row + 36])
                or raw_size > (extent + 511) // 512 * 512
                or (name in (b".text", b".rdata") and raw_size < extent)):
            raise ValueError(
                f"unsupported linked compiler section {name!r}: extent={extent} rva={rva:#x} "
                f"raw={raw_size}@{raw_at} flags={characteristics:#x} expected-rva={next_rva:#x}")
        # Preserve LLD's complete raw section, including executable alignment
        # fill, rather than silently replacing it while rewrapping the header.
        content = data[raw_at:raw_at + raw_size] if raw_size else b""
        sections.append((name, content, extent, characteristics))
        inventory.append({"name": name.decode("ascii"), "rva": rva, "bytes": extent,
                          "file_bytes": len(content), "flags": characteristics})
        next_rva += (extent + 4095) // 4096 * 4096
        next_raw += raw_size
    text = sections[0]
    expected_headers = max(1024, (table + 40 * count + 511) & ~511)
    if (names != [b".text", b".rdata", b".data"]
            or header_size != expected_headers or any(data[table + 40 * count:header_size])
            or image_size != next_rva or next_raw != len(data)
            or not 4096 <= entry < 4096 + min(len(text[1]), text[2])):
        raise ValueError(
            "linked compiler layout or entry is not the fixed three-section image: "
            f"names={names!r} headers={header_size}/{expected_headers} "
            f"image={image_size}/{next_rva} raw={next_raw}/{len(data)} "
            f"entry={entry:#x} text-end={4096 + min(len(text[1]), text[2]):#x}")
    image = image_factory(sections, entry, STACK)
    return image, {"entry_rva": entry, "stack_bytes": STACK, "sections": inventory}


def counted_translation(audit, compiler, compiler_data, source_dir):
    names, paths = source_manifest(source_dir)
    manifest = MANIFEST.read_bytes()
    snapshot = audit.write("guest.sources", manifest, "record guest source manifest", [MANIFEST])
    audit.report["source_manifest"] = {
        "path": str(MANIFEST), "snapshot": snapshot.name, **linux.identity(manifest)}
    audit.protect(*paths)
    audit.report["input_compiler"] = {"path": str(compiler), **linux.identity(compiler_data)}
    candidate = audit.write("host-CC", compiler_data, "import validated host-CC", [compiler])
    candidate.chmod(0o700)
    translation = audit.report["translation"] = {}
    raw = selfhost.translate_counted(
        audit, candidate, paths[0], list(zip(names[1:], paths[1:])), "compiler", translation)
    if raw.count(ROLE) != 1 or not raw.startswith(ROLE):
        raise ValueError("guest compiler translation did not emit one leading program role")
    return raw


def coff_object(audit, clang, name, source, origin):
    assembly = audit.write(name + ".coff.s", source + ABI_ASSEMBLY,
                           "adapt " + name + " for COFF", [origin])
    output = name + ".obj"
    audit.command("assemble " + name,
                  [clang, "--no-default-config", "--target=x86_64-pc-windows-msvc",
                   "-x", "assembler", "-c",
                   assembly, "-o", output], name + ".as.out", name + ".as.log",
                  inputs=[assembly], outputs=[output])
    return audit.work / output


def build(args, audit):
    (core, revision, image_factory, cpu, check_object, check_program,
     check_start, core_modules, start_source) = core_api(args.core)
    buildchain_revision, dirty = checkout(HERE.parent)
    if dirty:
        raise ValueError("guest compiler publication requires a clean Buildchain checkout")
    compiler_data, linux_repeat = linux_repeat_input(
        args.compiler, args.compiler_report, args.source_dir)
    linux_sources = [Path(args.source_dir).resolve(strict=True) / name
                     for name in REBUILD_MANIFEST.read_text().splitlines()]
    audit.report.update(
        buildchain={"revision": buildchain_revision, "dirty": dirty},
        linux_repeat=linux_repeat,
        core={"path": str(core), "revision": revision,
              "modules": [selfhost.file_identity(path) for path in core_modules],
              "user_entry": selfhost.file_identity(start_source)},
        target={"entry": "start", "adapter_entry": "program_main",
                "compiler_entry": "stream_main",
                "abi": "Mega-DOS AMD64 LP64 SysV counted streams", "stack_bytes": STACK,
                "stream_bindings": ["have_input", "have_output", "have_log", "read_byte",
                                    "write_byte", "write_log_byte"],
                "runtime_inputs": ["Core test/guest/x86_64/start.S -> start.obj",
                                   "generated compiler.obj", "compiler/guest_stream.s -> stream.obj"],
                "runtime_libraries": [], "default_libraries": False,
                "workspace_bytes": 1048576, "assembly_bytes": 786432,
                "diagnostic_bytes": 65536, "functions": 256, "nodes": 1024,
                "depth": 24, "objects": 128, "static_storage_bytes": 8388608})
    audit.report["driver"].append(selfhost.file_identity(Path(__file__).resolve()))
    audit.protect(MANIFEST, REBUILD_MANIFEST, STREAM, start_source,
                  args.compiler, args.compiler_report,
                  Path(sys.executable), *core_modules,
                  *linux_sources,
                  *(Path(row["path"]) for row in audit.report["driver"]))
    raw = counted_translation(audit, args.compiler, compiler_data, args.source_dir)
    stream = STREAM.read_bytes()
    audit.report["stream_source"] = {"path": str(STREAM), **linux.identity(stream)}
    compiler_coff = coff_compiler(raw)
    stream_coff = coff_stream(stream)
    audit.report["adaptation"] = {
        "compiler": {"input": linux.identity(raw), "output": linux.identity(compiler_coff)},
        "stream": {"input": linux.identity(stream), "output": linux.identity(stream_coff)}}
    clang = audit.tool("clang", args.clang, b"clang version",
                       ("--no-default-config", "--version"))
    lld = audit.tool("lld-link", args.lld_link, b"LLD")
    start_text = start_source.read_text()
    check_start(start_text, "start", "program_main")
    start_object = coff_object(audit, clang, "start", start_text.encode(), start_source)
    compiler_object = coff_object(
        audit, clang, "compiler", compiler_coff, audit.work / "compiler.raw.s")
    stream_object = coff_object(audit, clang, "stream", stream_coff, STREAM)
    check_object(Path("start.S"), cpu, start_object)
    check_object(Path("compiler.s"), cpu, compiler_object)
    check_object(Path("stream.s"), cpu, stream_object)
    linked = audit.work / "compiler.linked.exe"
    audit.command("link guest compiler",
                  [lld, "/entry:start", "/nodefaultlib", "/fixed",
                   "/base:0x40000000", "/subsystem:native", "/timestamp:0",
                   f"/stack:{STACK},{STACK}", "/out:" + str(linked),
                   start_object, compiler_object, stream_object], "link.out", "link.log",
                  inputs=[start_object, compiler_object, stream_object], outputs=[linked.name])
    image, layout = adapt_linked_pe(linked.read_bytes(), image_factory)
    check_program(image, cpu, "guest compiler")
    audit.report["pe"] = {**layout, **linux.identity(image)}
    candidate = audit.write("CC.EXE", image, "wrap Mega-DOS compiler image", [linked])
    candidate.chmod(0o700)
    selfhost.publish_executable(audit, candidate)


def main():
    started = perf_counter_ns()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True, type=Path,
                        help="Linux counted-stream CC from the same revision")
    parser.add_argument("--compiler-report", required=True, type=Path,
                        help="published Linux fixed-point rebuild report for --compiler")
    parser.add_argument("--source-dir", default=HERE, type=Path)
    parser.add_argument("--core", required=True, type=Path)
    parser.add_argument("--clang", default=os.environ.get("CLANG", "clang"))
    parser.add_argument("--lld-link", default=os.environ.get("LLD_LINK", "lld-link"))
    parser.add_argument("-o", "--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        if platform.system() != "Linux" or platform.machine() != "x86_64":
            raise ValueError("AMD64 Linux is required")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output = args.output.parent.resolve(strict=True) / args.output.name
        work = Path(tempfile.mkdtemp(prefix=f".{args.output.name}.", dir=args.output.parent))
        print(work, flush=True)
        audit = selfhost.Audit(work, args.output, "guest-seed", started)
        try:
            build(args, audit)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            audit.finish(str(exc))
            raise
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"guest_seed.py: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
