"""Rebuild the production CC twice entirely inside one Mega-DOS guest.

The host admits, transports and observes bytes; both generations are built
inside Mega-DOS. Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
import argparse
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re
from struct import pack, unpack_from
from tempfile import mkdtemp
from time import monotonic

CORE_IMPORT_ERROR = None
try:
    from test.q35.execution.check_compiler import ERROR, OK, get, put
    from test.q35.execution.check_native_copy import check_abi
    from test.q35.execution.check_streams import command
    from test.q35.execution.check_toolchain import incomplete, inventory, reservation_peak
    from test.q35.execution.compiler_output import proof_reply
    from test.q35.execution.object_output import check_collection
    from test.q35.execution.toolchain import balanced, drop
    from test.q35.execution.check_stack import frames
    from test.regression import REPORTS, save
    from test.self_host import checkout, prepare_machine
    from tools.build.ports import CPUS, ROOT as CORE_ROOT, check_program
    from tools.qemu.engine import PROFILES
    from tools.qemu.q35 import READY, STANDARD_VGA, guest
except ModuleNotFoundError as error:
    # Pure admission, framing, object and stack tests deliberately run without
    # a current Core checkout.  The executable observer still refuses to run.
    CORE_IMPORT_ERROR = error

    def missing_core(*_args, **_kwargs):
        raise RuntimeError("guest repeat requires the pinned current Core observer") \
            from CORE_IMPORT_ERROR

    ERROR = "Running\r\nOutput incomplete\r\nUser CS 33  exit 1"
    OK = "Running\r\nUser CS 33  exit 0"
    get = put = check_abi = command = incomplete = inventory = missing_core
    reservation_peak = proof_reply = check_collection = balanced = drop = missing_core
    frames = save = checkout = prepare_machine = check_program = guest = missing_core
    REPORTS = CORE_ROOT = Path(".")
    CPUS = {"x86_64": None}
    PROFILES = {"qemu10": None, "qemu11": None}
    READY, STANDARD_VGA = b"", ()

import guest_seed
from guest_fixture import source_frame

HERE = Path(__file__).resolve().parent
BUILDCHAIN = HERE.parent
IMPORTED_BUILDCHAIN = "438165f03df2984715244e89183982e5cbf13c25"
IMPORTED_CORE = "72b5b7b2ce191a27493be4907e4fa178615af94f"
CORE_REVISION = "14da20c41bb1b47956a0c1d4fa9ae3805dbd0f9b"
WRITER_CORE = "ac82d547e7a8ab3bd1ab0c38ef29e6761cb0c3ab"
STREAM = HERE / "guest_stream.s"
COMPILER_STACK, PROGRAM_STACK = 262144, 16384
SOURCE_CAPACITY, LOG_CAPACITY = 768 * 1024, 64 * 1024
OBJECT_CAPACITY, IMAGE_CAPACITY = 256 * 1024, 260 * 1024
AS_PROFILE = {"name": "production-compiler", "source_bytes": 1048576,
              "initialized_bytes": 262144, "bss_bytes": 8388608,
              "symbols": 4096, "fixups": 8192}
LD_PROFILE = {"name": "production-compiler", "input_bytes": 262144,
              "initialized_bytes": 262144, "bss_bytes": 8388608,
              "symbols": 4096, "relocations": 8192}
AS_DEFINITIONS = ["-DAS_SOURCE_SPACE=1048576", "-DAS_OBJECT_SPACE=262144",
                  "-DAS_BSS_LIMIT=8388608", "-DAS_SYMBOLS=4096", "-DAS_FIXUPS=8192"]
LD_DEFINITIONS = ["-DLD_LIMIT=262144", "-DLD_BSS_LIMIT=8388608",
                  "-DLD_SYMBOLS=4096", "-DLD_SITES=8192"]
PROGRAM_ABI = pack("<8sHHHHBBBBIII", b"Mega-DOS", 1, 32, 0, 0x8664,
                   1, 1, 1, 0, 0, 0, 0)


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def identity(data):
    return {"bytes": len(data), "sha256": sha256(data).hexdigest()}


def exact_id(value):
    if (not isinstance(value, dict) or not isinstance(value.get("bytes"), int)
            or value["bytes"] < 0 or not isinstance(value.get("sha256"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", value["sha256"])):
        raise ValueError("malformed artifact identity")
    return {key: value[key] for key in ("bytes", "sha256")}


def compiler_source_frame(directory=HERE):
    """Frame the exact 31-file closure and describe every transported byte."""
    names, paths = guest_seed.source_manifest(directory)
    manifest, root = guest_seed.MANIFEST.read_bytes(), paths[0].read_bytes()
    if b"\x1e" in root:
        raise ValueError(f"source contains frame separator: {paths[0]}")
    frame = bytearray(root + b"\x1eH\n")
    rows = [{"name": names[0], "path": str(paths[0]), "offset": 0, **identity(root)}]
    for name, path in zip(names[1:], paths[1:]):
        data = path.read_bytes()
        if b"\x1e" in data:
            raise ValueError(f"source contains frame separator: {path}")
        encoded = name.encode("ascii")
        frame.extend(encoded + b"\n")
        rows.append({"name": name, "path": str(path), "offset": len(frame), **identity(data)})
        frame.extend(data + b"\x1e")
    original = sum(row["bytes"] for row in rows)
    return bytes(frame), {"manifest": {"path": str(guest_seed.MANIFEST), **identity(manifest)},
                          "files": rows, "original_bytes": original,
                          "framing_bytes": len(frame)-original, "frame": identity(frame)}


class Transport:
    """Permit only declared original/support uploads and record their order."""
    ALLOWED = {("seeds", "ICC"), ("seeds", "AS"), ("seeds", "LD"),
               ("generation-1", "SRC1"), ("generation-1", "GS1"),
               ("generation-2", "SRC2"), ("generation-2", "GS2"),
               ("program-37", "I37"), ("program-38", "I38"),
               ("short-38", "F38"), ("retry-38", "R38I")}

    def __init__(self, port, ledger, uploader=put):
        self.port, self.ledger, self.uploader = port, ledger, uploader

    def send(self, phase, name, data, origin):
        if (phase, name) not in self.ALLOWED:
            raise ValueError(f"host upload is not an original/support input: {phase}/{name}")
        row = {"phase": phase, "name": name, "origin": origin, "identity": identity(data),
               "upload_ms": self.uploader(self.port, name, data)}
        self.ledger.append(row)
        return row


def admit_imported_cc(path, report_path, source_dir=HERE):
    """Admit only the published #43 image and its unchanged source closure."""
    path, report_path = Path(path).resolve(strict=True), Path(report_path).resolve(strict=True)
    image, report_bytes = path.read_bytes(), report_path.read_bytes()
    report, image_id = json.loads(report_bytes), identity(image)
    target, linux_repeat = report.get("target", {}), report.get("linux_repeat", {})
    qualification = linux_repeat.get("qualification", {})
    runtime_inputs = target.get("runtime_inputs")
    try:
        published = Path(report.get("output", "")).resolve(strict=True)
    except (OSError, TypeError):
        published = None
    if (report.get("action") != "guest-seed" or report.get("status") != "published"
            or report.get("buildchain") != {"revision": IMPORTED_BUILDCHAIN, "dirty": []}
            or report.get("core", {}).get("revision") != IMPORTED_CORE
            or exact_id(report.get("pe", {})) != image_id
            or exact_id(report.get("artifacts", {}).get("CC.EXE", {})) != image_id
            or published != path or target.get("entry") != "start"
            or target.get("adapter_entry") != "program_main"
            or target.get("compiler_entry") != "stream_main"
            or target.get("stack_bytes") != COMPILER_STACK
            or report.get("pe", {}).get("stack_bytes") != COMPILER_STACK
            or target.get("stream_bindings") != ["have_input", "have_output", "have_log",
                                                   "read_byte", "write_byte", "write_log_byte"]
            or not isinstance(runtime_inputs, list) or len(runtime_inputs) != 3
            or target.get("runtime_libraries") != [] or target.get("default_libraries") is not False
            or qualification.get("status") != "passed"
            or exact_id(qualification.get("translator", {})) != exact_id(linux_repeat.get("compiler", {}))):
        raise ValueError("imported compiler is not the published #43 guest seed")
    frame, source = compiler_source_frame(source_dir)
    recorded, headers = report.get("translation", {}), report.get("translation", {}).get("headers", [])
    if [row.get("name") for row in headers] != [row["name"] for row in source["files"][1:]]:
        raise ValueError("imported compiler source order changed")
    closure = [(source["files"][0], recorded.get("root", {})),
               *zip(source["files"][1:], headers)]
    if (any(exact_id(expected) != exact_id(actual) for actual, expected in closure)
            or exact_id(report.get("source_manifest", {})) != exact_id(source["manifest"])
            or exact_id(report.get("artifacts", {}).get("compiler.frame", {})) != identity(frame)):
        raise ValueError("current compiler source closure differs from #43")
    check_program(image, CPUS["x86_64"], "ICC")
    return image, {"image": image_id,
                   "report": {"path": str(report_path), **identity(report_bytes)},
                   "buildchain": report["buildchain"], "core": report["core"],
                   "target": target, "pe": report["pe"], "linux_repeat": linux_repeat,
                   "source_manifest": report["source_manifest"]}


def admit_guest_tool(path, manifest_path, *, name, source, profile, definitions,
                     buildchain_revision):
    """Admit one clean, opt-in compiler-capacity Stage-0 support image."""
    path, manifest_path = Path(path).resolve(strict=True), Path(manifest_path).resolve(strict=True)
    image, manifest_bytes = path.read_bytes(), manifest_path.read_bytes()
    manifest, image_id = json.loads(manifest_bytes), identity(image)
    if (manifest.get("target") != "x86_64-q35" or manifest.get("core") != WRITER_CORE
            or manifest.get("buildchain") != buildchain_revision or manifest.get("dirty") is not False
            or manifest.get("experiment") != "compiler-" + Path(source).stem
            or not isinstance(manifest.get("clang"), str) or not manifest["clang"]
            or not isinstance(manifest.get("lld"), str) or not manifest["lld"]
            or manifest.get("file") != path.name
            or {key: manifest.get(key) for key in ("bytes", "sha256")} != image_id
            or manifest.get("source_sha256") != sha256(Path(source).read_bytes()).hexdigest()
            or manifest.get("profile") != profile or manifest.get("compile_definitions") != definitions):
        raise ValueError(f"unsupported or dirty compiler {name} seed")
    check_program(image, CPUS["x86_64"], name)
    return image, {"image": image_id,
                   "manifest": {"path": str(manifest_path), **identity(manifest_bytes)},
                   "origin": "Stage 0 cross-build with Clang/LLD and archived Core", **manifest}


def pe_inventory(image, name, stack):
    """Independently inventory fixed PE sections and the stack request."""
    check_program(image, CPUS["x86_64"], name)
    pe, = unpack_from("<I", image, 60)
    _, count, _, _, _, optional, _ = unpack_from("<HHIIIHH", image, pe + 4)
    opt = pe + 24
    entry, base = unpack_from("<I4xQ", image, opt + 16)
    reserve, commit = unpack_from("<QQ", image, opt + 72)
    require(reserve == commit == stack, f"Unexpected {name} stack request")
    rows = []
    for index in range(count):
        at = opt + optional + index * 40
        extent, rva, raw_size, raw = unpack_from("<IIII", image, at + 8)
        flags, = unpack_from("<I", image, at + 36)
        rows.append({"name": image[at:at+8].rstrip(b"\0").decode("ascii"), "rva": rva,
                     "bytes": extent, "file_bytes": raw_size, "file_offset": raw, "flags": flags})
    return {"entry_rva": entry, "image_base": base, "stack_reserve": reserve,
            "stack_commit": commit, "sections": rows, **identity(image)}


def check_program_object(obj, name):
    """Validate a role-bearing guest COFF without assuming a tiny layout."""
    require(len(obj) >= 20, f"{name} has a short COFF header")
    machine, sections, _, table, symbols, optional, _ = unpack_from("<HHIIIHH", obj)
    first, symbol_end = 20 + 40 * sections, table + 18 * symbols
    require(machine == 0x8664 and 2 <= sections <= 6 and not optional
            and first <= table <= len(obj) and symbol_end + 4 <= len(obj),
            f"{name} has invalid COFF bounds")
    strings, = unpack_from("<I", obj, symbol_end)
    require(strings >= 4 and symbol_end + strings <= len(obj),
            f"{name} has invalid COFF strings")
    markers = []
    for index in range(sections):
        at = 20 + 40 * index
        section = obj[at:at+8].rstrip(b"\0")
        size, raw, relocations, count, flags = unpack_from("<III4xH2xI", obj, at + 16)
        if size:
            require((raw == 0 and section == b".bss")
                    or (first <= raw <= table and size <= table - raw),
                    f"{name} has invalid {section!r} bytes")
        require(not count or (first <= relocations <= table
                              and count * 10 <= table - relocations),
                f"{name} has invalid {section!r} relocations")
        for offset in range(relocations, relocations + count * 10, 10):
            _, symbol, _ = unpack_from("<IIH", obj, offset)
            require(symbol < symbols, f"{name} relocation names an absent symbol")
        if section == b".mdabi":
            require(flags & 0x800 and not count and raw,
                    f"{name} has an invalid role ABI section")
            markers.append(obj[raw:raw+size])
    require(markers == [PROGRAM_ABI], f"{name} has the wrong program ABI")
    return {"sections": sections, "symbols": symbols, **identity(obj)}


def compiler_stack_evidence(assembly):
    """Bound fixed frames while recognizing only three source-bounded SCCs."""
    pattern = rb"(?m)^(\w+):\n pushq %rbp\n movq %rsp, %rbp\n subq \$(\d+), %rsp\n"
    starts = list(re.finditer(pattern, assembly))
    if not starts:
        raise ValueError("compiler assembly has no reviewed fixed frames")
    sizes, calls = {}, {}
    for index, match in enumerate(starts):
        end = starts[index+1].start() if index+1 < len(starts) else len(assembly)
        name = match[1].decode("ascii")
        if name in sizes:
            raise ValueError("duplicate compiler function label")
        sizes[name] = 16 + int(match[2])
        calls[name] = {value.decode("ascii") for value in
                       re.findall(rb"(?m)^ call (\w+)$", assembly[match.end():end])}
    external = {"have_input", "have_output", "have_log", "read_byte",
                "write_byte", "write_log_byte"}
    if set().union(*calls.values()) - sizes.keys() != external:
        raise ValueError("compiler call graph has unknown external targets")
    for name in external:
        sizes[name], calls[name] = 8, set()
    index = 0
    indices, lows, pending, active, components = {}, {}, [], set(), []

    def visit(node):
        nonlocal index
        indices[node] = lows[node] = index
        index += 1
        pending.append(node)
        active.add(node)
        for target in calls[node]:
            if target not in indices:
                visit(target)
                lows[node] = min(lows[node], lows[target])
            elif target in active:
                lows[node] = min(lows[node], indices[target])
        if lows[node] == indices[node]:
            group = set()
            while True:
                member = pending.pop()
                active.remove(member)
                group.add(member)
                if member == node:
                    break
            if len(group) > 1 or node in calls[node]:
                components.append(group)

    for name in sizes:
        if name not in indices:
            visit(name)
    expected = [frozenset(("expression", "atom", "member")),
                frozenset(("lower", "member_address")),
                frozenset(("statement", "conditional", "loop_statement"))]
    if {frozenset(row) for row in components} != set(expected):
        raise ValueError(f"changed compiler recursion graph: {components!r}")
    if "stream_main" not in sizes:
        raise ValueError("compiler assembly has no stream_main")
    # Collapse recursive SCCs before finding a longest path. Charge every
    # member frame at every guarded level: 24 levels plus the rejecting
    # activation for expression/lowering, and independent 16-level scope
    # and control guards plus the rejecting activation for statements.
    groups = list(expected)
    grouped = set().union(*expected)
    groups.extend(frozenset((name,)) for name in sizes if name not in grouped)
    owner = {name: index for index, group in enumerate(groups) for name in group}
    multipliers = {0: 25, 1: 25, 2: 33}
    weights = [sum(sizes[name] for name in group) * multipliers.get(index, 1)
               for index, group in enumerate(groups)]
    edges = [set() for _ in groups]
    for name, targets in calls.items():
        for target in targets:
            if owner[name] != owner[target]:
                edges[owner[name]].add(owner[target])

    @lru_cache(None)
    def peak(group):
        return weights[group] + max((peak(target) for target in edges[group]), default=0)

    compiler = peak(owner["stream_main"])
    total = 56 + compiler  # Native entry CALL plus guest-stream adapter frame.
    if total > COMPILER_STACK:
        raise ValueError(f"compiler fixed-frame bound {total} exceeds stack")
    return {"assembly": identity(assembly), "functions": len(starts),
            "recursive_components": [sorted(row) for row in expected],
            "source_limits": {"expression_depth": 24, "lower_depth": 24,
                              "scope_control_depth": 16},
            "scc_frame_charges": {"expression": weights[0], "lower": weights[1],
                                  "statement": weights[2]},
            "compiler_fixed_frame_bytes": compiler, "adapter_and_entry_bytes": 56,
            "static_bound_bytes": total, "stack_reserve_bytes": COMPILER_STACK}


class RepeatBoot:
    """Record long-running compiler stages without the shared 15-second limit."""
    def __init__(self, port, folder, record):
        self.port, self.folder, self.record = port, folder, record
        (folder / "boot.txt").write_bytes(port.ready())
        self.initial = frames(port)
        self.empty = inventory(port, record)
        require(not self.initial.owned and b" COMPLETE" not in self.empty, "Dirty boot")
        record.update(initial=self.initial._asdict(), commands=[], peak_slots=0)

    def sample(self, row=None):
        listing = inventory(self.port, self.record, row)
        slots = len(re.findall(rb"(?m)^\w+ +\d+ +\d+ +\w+\r$", listing))
        self.record["peak_slots"] = max(self.record["peak_slots"], slots)
        if row is not None:
            row["buffer_slots"] = slots
        return listing

    def run(self, line, reply=OK, timeout=90):
        row = {"command": line}
        self.record["commands"].append(row)
        self.sample(row)
        started = monotonic()
        self.port.write(line.encode() + b"\r\n")
        actual = self.port.until(b"*", timeout=timeout, alternate=READY).decode()
        require(actual == reply + "\r\n*", f"{line} returned {actual!r}, expected {reply!r}")
        row.update(reply=actual, elapsed_ms=round((monotonic()-started)*1000, 2),
                   after=balanced(self.port, self.initial, line))
        if reply.startswith("Running\r\n"):
            row["reservation_peak_frames"] = reservation_peak(self.port, row["after"]["peak"])
            row["reservation_peak_bytes"] = row["reservation_peak_frames"] * 4096
        return row


def compiler_log(log, frame, assembly):
    match = re.search(rb"(?m)^source=(\d+) assembly=(\d+) peak_nodes=(\d+)\r\ncompiled\r\n$", log)
    require(match and tuple(map(int, match.groups())) == (len(frame), len(assembly), 824),
            "Unexpected full compiler diagnostic summary")
    require(assembly.startswith(b".role program\n")
            and assembly.count(b".role program\n") == 1,
            "Compiler assembly requires exactly one program role")
    return {"source_bytes": len(frame), "assembly_bytes": len(assembly), "peak_nodes": 824}


def names_in(listing):
    return sorted(value.decode() for value in
                  re.findall(rb"(?m)^(\w+) +\d+ +\d+ +\w+\r$", listing))


def build_generation(boot, transport, number, translator_info, frame, stream):
    """Translate, assemble, collect and link one CC without host build work."""
    port = boot.port
    label, prefix = f"generation-{number}", f"G{number}"
    folder = boot.folder / label
    folder.mkdir()
    source_name, assembly_name, cc_log_name = f"SRC{number}", prefix+"S", prefix+"CL"
    compiler_object, stream_input, stream_object = prefix+"O", f"GS{number}", prefix+"GO"
    collection, image_name = prefix+"PK", f"CC{number}"
    translator = translator_info["name"]
    row = {"translator": translator_info, "capacities": {
        "assembly": SOURCE_CAPACITY, "diagnostic": LOG_CAPACITY,
        "object": OBJECT_CAPACITY, "collection": OBJECT_CAPACITY, "image": IMAGE_CAPACITY}}
    transport.send(label, source_name, frame, "31 original compiler source files")
    command(port, f"create {assembly_name} 768K")
    command(port, f"create {cc_log_name} 64K")
    cc_run = boot.run(f"run {translator} {source_name} {assembly_name} {cc_log_name}")
    source_copy = get(port, source_name, folder / "compiler.frame")
    assembly = get(port, assembly_name, folder / "compiler.raw.s")
    cc_log = get(port, cc_log_name, folder / "compiler.cc.log")
    require(source_copy == frame, "Guest compiler input changed")
    row.update(cc_run=cc_run, measurements=compiler_log(cc_log, frame, assembly),
               static_stack=compiler_stack_evidence(assembly))
    drop(port, source_name, cc_log_name)

    command(port, f"create {compiler_object} 256K")
    command(port, "create ALOG 512")
    as_compiler = boot.run(f"run AS {assembly_name} {compiler_object} ALOG")
    compiler_obj = get(port, compiler_object, folder / "compiler.obj")
    compiler_as_log = get(port, "ALOG", folder / "compiler.as.log")
    require(compiler_as_log == b"assembled\r\n", "Unexpected compiler AS log")
    compiler_object_inventory = check_program_object(compiler_obj, compiler_object)
    drop(port, assembly_name, "ALOG")

    transport.send(label, stream_input, stream, "verbatim compiler/guest_stream.s")
    command(port, f"create {stream_object} 16K")
    command(port, "create ALOG 512")
    as_stream = boot.run(f"run AS {stream_input} {stream_object} ALOG")
    stream_copy = get(port, stream_input, folder / "guest_stream.s")
    stream_obj = get(port, stream_object, folder / "stream.obj")
    stream_as_log = get(port, "ALOG", folder / "stream.as.log")
    require(stream_copy == stream and stream_as_log == b"assembled\r\n",
            "Guest stream source or AS log changed")
    stream_object_inventory = check_program_object(stream_obj, stream_object)
    drop(port, stream_input, "ALOG")

    command(port, f"create {collection} 256K")
    collect_command = f"objects {collection} {compiler_object} {stream_object}"
    collect_started = monotonic()
    collect_reply = command(port, collect_command)
    collection_stage = {"command": collect_command, "reply": collect_reply,
                        "elapsed_ms": round((monotonic()-collect_started)*1000, 2)}
    packed = get(port, collection, folder / "compiler.mdl")
    check_collection(packed, [compiler_obj, stream_obj], limit=OBJECT_CAPACITY)
    command(port, f"create {image_name} 260K")
    command(port, "create LLOG 512")
    ld_run = boot.run(f"run LD {collection} {image_name} LLOG")
    image = get(port, image_name, folder / "CC.EXE")
    ld_log = get(port, "LLOG", folder / "LD.log")
    require(ld_log == b"linked\r\n", "Unexpected compiler LD log")
    row.update(products={
        "source": identity(source_copy), "cc_log": identity(cc_log),
        "assembly": identity(assembly), "compiler_object": identity(compiler_obj),
        "compiler_as_log": identity(compiler_as_log), "stream_source": identity(stream_copy),
        "stream_object": identity(stream_obj), "stream_as_log": identity(stream_as_log),
        "collection": identity(packed), "ld_log": identity(ld_log), "image": identity(image)},
        member_bytes=[len(compiler_obj), len(stream_obj)],
        object_inventory={"compiler": compiler_object_inventory,
                          "stream": stream_object_inventory},
        pe=pe_inventory(image, image_name, COMPILER_STACK),
        collection=collection_stage,
        runs={"cc": cc_run, "compiler_as": as_compiler, "stream_as": as_stream, "ld": ld_run})
    return row, {"frame": source_copy, "cc_log": cc_log, "assembly": assembly,
                 "compiler_object": compiler_obj, "compiler_as_log": compiler_as_log,
                 "stream": stream_copy, "stream_object": stream_obj,
                 "stream_as_log": stream_as_log, "collection": packed,
                 "ld_log": ld_log, "image": image}


def purge_generation(boot, old_translator, number, survivor):
    """Remove the old CC and every retained intermediate, then prove absence."""
    port, prefix = boot.port, f"G{number}"
    before = boot.sample()
    for name in (old_translator, prefix+"O", prefix+"GO", prefix+"PK", "LLOG"):
        drop(port, name)
    after = boot.sample()
    require(names_in(after) == sorted(("AS", "LD", survivor)),
            f"Unexpected buffers after generation purge {after!r}")
    ledger = frames(port)
    reply = command(port, "run " + old_translator, "RUN refused No such buffer")
    require(boot.sample() == after and frames(port) == ledger,
            "Missing compiler refusal changed guest state")
    return {"removed": old_translator, "before": before.decode(), "after": after.decode(),
            "survivors": names_in(after), "refusal": reply, "frames": ledger._asdict()}


def compare_generation_products(first, second):
    fields = ("frame", "cc_log", "assembly", "compiler_object", "compiler_as_log",
              "stream", "stream_object", "stream_as_log", "collection", "ld_log", "image")
    differences = [name for name in fields if first[name] != second[name]]
    require(not differences, f"Guest compiler generations differ: {differences}")
    return {"equal_products": list(fields),
            "allowed_non_product_differences": ["translator name and origin", "buffer names",
                                                "evidence paths", "elapsed times"],
            "imported_image_expected_to_differ": True}


def build_program(boot, transport, phase, input_name, assembly_name, object_name,
                  program_name, frame, answer):
    port = boot.port
    folder = boot.folder / phase
    folder.mkdir()
    transport.send(phase, input_name, frame, "independent root.c and answer.h")
    cc_log_name = assembly_name + "L"
    command(port, f"create {assembly_name} 64K")
    command(port, f"create {cc_log_name} 64K")
    cc_run = boot.run(f"run CC2 {input_name} {assembly_name} {cc_log_name}")
    frame_copy = get(port, input_name, folder / "program.frame")
    assembly = get(port, assembly_name, folder / "program.s")
    cc_log = get(port, cc_log_name, folder / "CC.log")
    require(frame_copy == frame and cc_log.endswith(b"compiled\r\n"),
            "Independent program translation changed input or failed")
    drop(port, input_name, cc_log_name)
    command(port, f"create {object_name} 16K")
    command(port, "create ALOG 512")
    as_run = boot.run(f"run AS {assembly_name} {object_name} ALOG")
    obj = get(port, object_name, folder / "program.obj")
    as_log = get(port, "ALOG", folder / "AS.log")
    require(as_log == b"assembled\r\n", "Unexpected program AS log")
    check_abi(obj)
    object_inventory = {"abi": "MD0-SYSV-LP64-NR", **identity(obj)}
    drop(port, assembly_name, "ALOG")
    command(port, f"create {program_name} 16K")
    command(port, "create LLOG 512")
    ld_run = boot.run(f"run LD {object_name} {program_name} LLOG")
    image = get(port, program_name, folder / "program.exe")
    ld_log = get(port, "LLOG", folder / "LD.log")
    require(ld_log == b"linked\r\n", "Unexpected program LD log")
    pe = pe_inventory(image, program_name, PROGRAM_STACK)
    drop(port, object_name, "LLOG")
    boot.run(f"run {program_name}", proof_reply(answer))
    return ({"answer": answer, "products": {
        "frame": identity(frame_copy), "cc_log": identity(cc_log),
        "assembly": identity(assembly), "object": identity(obj),
        "as_log": identity(as_log), "ld_log": identity(ld_log), "image": identity(image)},
        "pe": pe, "object_inventory": object_inventory,
        "runs": {"cc": cc_run, "as": as_run, "ld": ld_run}},
        {"frame": frame_copy, "cc_log": cc_log, "assembly": assembly, "object": obj,
         "as_log": as_log, "ld_log": ld_log, "image": image})


def short_output(boot, transport, frame, assembly):
    port = boot.port
    folder = boot.folder / "short-38"
    folder.mkdir()
    transport.send("short-38", "F38", frame, "edited root.c and answer.h")
    command(port, f"create SHORT {len(assembly)-1}")
    command(port, "create SLOG 64K")
    run = boot.run("run CC2 F38 SHORT SLOG", ERROR)
    prefix = incomplete(port, "SHORT", folder / "short.s", "AS")
    log = get(port, "SLOG", folder / "short.log")
    retained = get(port, "F38", folder / "retained.frame")
    require(prefix == assembly[:-1] and retained == frame
            and log.endswith(f"byte {len(frame)} - output full\r\n".encode())
            and not log.endswith(b"compiled\r\n"),
            "One-byte-short compiler output was not preserved exactly")
    row = {"run": run, "frame": identity(retained), "prefix": identity(prefix),
           "diagnostic": identity(log), "diagnostic_text": log.decode("ascii")}
    drop(port, "F38", "SHORT", "SLOG")
    return row


def run(machine, disk, folder, images, frames_pair, stream, record):
    started = monotonic()
    guest_record = record["guest_results"] = {"uploads": [], "generations": {},
                                               "removals": [], "qualification": {}}
    with guest(*machine, disk, extra=STANDARD_VGA, evidence_dir=folder) as port:
        boot = RepeatBoot(port, folder, guest_record)
        transport = Transport(port, guest_record["uploads"])
        for name in ("ICC", "AS", "LD"):
            transport.send("seeds", name, images[name], record["seeds"][name]["origin"])
        seeded = boot.sample()
        require(names_in(seeded) == ["AS", "ICC", "LD"], "Unexpected seed inventory")
        record["seed_inventory"] = seeded.decode()

        first, first_data = build_generation(
            boot, transport, 1,
            {"name": "ICC", "origin": "published #43 off-box compiler seed",
             "identity": identity(images["ICC"])}, frames_pair[0], stream)
        guest_record["generations"]["generation-1"] = first
        guest_record["removals"].append(purge_generation(boot, "ICC", 1, "CC1"))
        upload_start = len(guest_record["uploads"])
        second, second_data = build_generation(
            boot, transport, 2,
            {"name": "CC1", "origin": "generation-1 guest-built compiler",
             "identity": identity(first_data["image"])}, frames_pair[1], stream)
        second_uploads = guest_record["uploads"][upload_start:]
        require([(row["phase"], row["name"]) for row in second_uploads]
                == [("generation-2", "SRC2"), ("generation-2", "GS2")],
                "Generation 2 transported a generated product")
        guest_record["generations"]["generation-2"] = second
        guest_record["comparison"] = compare_generation_products(first_data, second_data)
        guest_record["removals"].append(purge_generation(boot, "CC1", 2, "CC2"))
        missing = boot.sample()
        for name in ("ICC", "CC1"):
            ledger = frames(port)
            reply = command(port, "run " + name, "RUN refused No such buffer")
            require(boot.sample() == missing and frames(port) == ledger,
                    f"Missing {name} refusal changed state")
            guest_record["removals"].append({"removed": name, "after": missing.decode(),
                                             "survivors": names_in(missing),
                                             "refusal": reply, "frames": ledger._asdict()})

        q = guest_record["qualification"]
        frame37, frame38 = source_frame(37), source_frame(38)
        changes = [index for index, values in enumerate(zip(frame37, frame38))
                   if values[0] != values[1]]
        require(len(frame37) == len(frame38) and len(changes) == 1
                and frame37[changes[0]:changes[0]+1] == b"7"
                and frame38[changes[0]:changes[0]+1] == b"8", "Unexpected header edit")
        q["frame_edit"] = {"offset": changes[0], "before": 55, "after": 56,
                           "frame_37": identity(frame37), "frame_38": identity(frame38)}
        q["program_37"], data37 = build_program(
            boot, transport, "program-37", "I37", "S37", "O37", "P37", frame37, 37)
        q["program_38"], data38 = build_program(
            boot, transport, "program-38", "I38", "S38", "O38", "P38", frame38, 38)
        boot.run("run P37", proof_reply(37))
        boot.run("run P38", proof_reply(38))
        q["short_output"] = short_output(boot, transport, frame38, data38["assembly"])
        for name, expected in (("CC2", second_data["image"]), ("AS", images["AS"]),
                               ("LD", images["LD"]), ("P37", data37["image"]),
                               ("P38", data38["image"])):
            require(get(port, name, folder / (name + ".retained")) == expected,
                    f"{name} changed during failed translation")
        boot.run("run P37", proof_reply(37))
        boot.run("run P38", proof_reply(38))
        q["retry_38"], retry = build_program(
            boot, transport, "retry-38", "R38I", "R38S", "R38O", "R38", frame38, 38)
        require(retry == data38, "Clean retry changed edited guest program products")
        q["retry_equal"] = {name: identity(retry[name]) for name in retry}
        for name, answer in (("P37", 37), ("P38", 38), ("R38", 38)):
            boot.run("run " + name, proof_reply(answer))
        final_expected = {"AS": images["AS"], "LD": images["LD"],
                          "CC2": second_data["image"], "P37": data37["image"],
                          "P38": data38["image"], "R38": retry["image"]}
        q["retained"] = {}
        for name, expected in final_expected.items():
            actual = get(port, name, folder / (name + ".final"))
            require(actual == expected, f"Final retained {name} changed")
            q["retained"][name] = identity(actual)
        for name in ("P37", "P38", "R38", "CC2", "AS", "LD"):
            drop(port, name)
        guest_record["final"] = balanced(port, boot.initial, "guest compiler repeat")
        require(port.line(b"buffers") == boot.empty, "Guest compiler repeat leaked buffers")
    guest_record["elapsed_ms"] = round((monotonic()-started)*1000, 2)


def main():
    if CORE_IMPORT_ERROR is not None:
        raise RuntimeError("guest repeat requires the pinned current Core observer") \
            from CORE_IMPORT_ERROR
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True, type=Path)
    parser.add_argument("--compiler-report", required=True, type=Path)
    parser.add_argument("--assembler", required=True, type=Path)
    parser.add_argument("--assembler-manifest", required=True, type=Path)
    parser.add_argument("--linker", required=True, type=Path)
    parser.add_argument("--linker-manifest", required=True, type=Path)
    parser.add_argument("--evidence-root", type=Path, default=REPORTS)
    parser.add_argument("--engine-profile", choices=tuple(PROFILES), default="qemu10")
    parser.add_argument("--qemu")
    parser.add_argument("--resources")
    parser.add_argument("--code")
    parser.add_argument("--vars")
    args = parser.parse_args()
    args.evidence_root.mkdir(parents=True, exist_ok=True)
    folder = Path(mkdtemp(prefix="compiler-repeat-", dir=args.evidence_root)).resolve()
    print("Mega-DOS guest compiler repeat evidence", folder, flush=True)
    record = {"suite": "Mega-DOS guest compiler repeat", "engine_profile": args.engine_profile,
              "scope": {"reproduced": "full preprocessing and C compiler",
                        "support": "identified imported AS/LD production-compiler profiles",
                        "excluded": ["AS/LD reproduction", "all-Stage-0 reproduction",
                                     "Stage 1 acceptance", "complete C23 coverage"]},
              "separation": {"host": ["admit exact inputs", "frame original files",
                                       "transport and observe bytes"],
                             "guest": ["preprocess and translate both CC generations",
                                       "assemble, collect and link both CC generations"]}}
    try:
        revision, dirty = checkout(BUILDCHAIN)
        require(not dirty, "Guest repeat requires a clean Buildchain checkout")
        record["buildchain"] = {"base": IMPORTED_BUILDCHAIN,
                                "observer_revision": revision, "dirty": False}
        core_revision, core_dirty = checkout(CORE_ROOT)
        require(not core_dirty and core_revision == CORE_REVISION,
                f"Guest repeat requires clean Core {CORE_REVISION}")
        record["core"] = {"path": str(Path(CORE_ROOT).resolve()),
                          "base_revision": IMPORTED_CORE, "revision": core_revision,
                          "dirty": False, "collector_limit": OBJECT_CAPACITY}
        frame1, source1 = compiler_source_frame()
        frame2, source2 = compiler_source_frame()
        require(frame1 == frame2 and source1 == source2, "Original source framing is unstable")
        record["source"] = {**source1, "second_frame": identity(frame2)}
        imported, imported_row = admit_imported_cc(args.compiler, args.compiler_report)
        assembler, as_row = admit_guest_tool(
            args.assembler, args.assembler_manifest, name="AS",
            source=BUILDCHAIN / "experiments/as/as.c", profile=AS_PROFILE,
            definitions=AS_DEFINITIONS, buildchain_revision=revision)
        linker, ld_row = admit_guest_tool(
            args.linker, args.linker_manifest, name="LD",
            source=BUILDCHAIN / "experiments/ld/ld.c", profile=LD_PROFILE,
            definitions=LD_DEFINITIONS, buildchain_revision=revision)
        stream = STREAM.read_bytes()
        require(identity(stream) == {"bytes": 3699,
                                     "sha256": "e529460df36a3f36057900788093e425916ef1b725556cd509c03fb545f87a74"},
                "Guest stream adapter changed")
        record["seeds"] = {
            "ICC": {"origin": "published #43 off-box compiler seed", **imported_row},
            "AS": as_row, "LD": ld_row,
            "guest_stream": {"origin": "verbatim Buildchain support source", **identity(stream)}}
        machine, disk = prepare_machine(args, folder, record)
        save(folder, record, "pending")
        run(machine, disk, folder, {"ICC": imported, "AS": assembler, "LD": linker},
            (frame1, frame2), stream, record)
    except Exception as exc:
        save(folder, dict(record, error=str(exc)), "failed")
        raise
    save(folder, record, "passed")
    print("Mega-DOS guest compiler repeat passed")


if __name__ == "__main__":
    main()
