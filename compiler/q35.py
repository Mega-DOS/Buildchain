"""Build production CC from the host-preprocessed source on Q35, then run original C.

See compiler/README.md for the Core and Stage 0 revisions.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
from pathlib import Path
import re
from time import monotonic

from cases import pairs
import charmap_proof as charmap
from external import CALLS, reference_image
from q35_calls import external_calls, translate
from q35_headers import header_checks
from q35_stack import trace_options
from q35_workspace import workspace_checks
import stage0_source
from test.assembly_frames import check_frames
from test.q35.execution.check_compiler import ERROR, get, put
from test.q35.execution.check_native_copy import check_abi
from test.q35.execution.check_streams import command
from test.q35.execution.check_toolchain import Boot, incomplete, inventory
from test.q35.execution.compiler_output import proof_reply
from test.q35.execution.toolchain import balanced, drop, identity, program_stack
from test.q35.startup.check_guest import require
from test.self_host import checkout, qualify
from test.toolchain import TOOLS
from tools.build.ports import CPUS, check_program
from tools.qemu.q35 import STANDARD_VGA, guest

HERE = Path(__file__).resolve().parent
STAGE0 = "9ab82c03c4db6270562156b416c1a30329f31939"
ANSWER = 4294967297


def sources(build, record):
    require(all(pin["buildchain"] == STAGE0 for pin in TOOLS.values()), "Wrong Core seed set")
    record["compiler_revision"], record["compiler_dirty"] = checkout(HERE.parent)
    compiler = stage0_source.source()
    record["compiler_source"] = identity(compiler)
    return compiler, (HERE / "witness.c").read_bytes(), (HERE / "boundary.c").read_bytes()


def retry(boot, source):
    """Keep the original 8 KiB BREAK and short-write control."""
    port, folder = boot.port, boot.folder / "retry"
    folder.mkdir()
    padded = source.ljust(8192, b" ")
    (folder / "source.c").write_bytes(padded)
    put(port, "INPUT", padded)
    aborted = boot.interrupt("NATIVE")
    command(port, "create ORIGINAL 32K")
    command(port, "create LOG 4K")
    boot.run("run NATIVE INPUT ORIGINAL LOG")
    assembly = get(port, "ORIGINAL", folder / "expected.s")
    log = get(port, "LOG", folder / "expected.log")
    require(len(aborted) < len(assembly) and assembly.startswith(aborted), "Abort mismatch")
    drop(port, "LOG")
    failures = boot.record["failures"] = {"input": identity(padded)}

    command(port, "create NOLOG 32K")
    boot.run("run NATIVE INPUT NOLOG", "Running\r\nOutput incomplete\r\nUser CS 33  exit 2")
    require(not incomplete(port, "NOLOG", folder / "missing.s", "AS"), "Missing log accepted")
    drop(port, "NOLOG")

    command(port, f"create SHORT {len(assembly)-1}")
    command(port, "create LOG 512")
    boot.run("run NATIVE INPUT SHORT LOG", ERROR)
    prefix = incomplete(port, "SHORT", folder / "short.s", "AS")
    message = get(port, "LOG", folder / "short.log")
    require(prefix == assembly[:-1] and message == b"byte 8192 - output full\r\n",
            "Short assembly mismatch")
    failures["short_output"] = identity(prefix)
    drop(port, "SHORT", "LOG")

    command(port, "create FULL 32K")
    command(port, f"create LOG {len(log)-1}")
    boot.run("run NATIVE INPUT FULL LOG",
             "Running\r\nOutput incomplete\r\nDiagnostics incomplete\r\nUser CS 33  exit 2")
    text = incomplete(port, "FULL", folder / "short-log.s", "AS")
    short = incomplete(port, "LOG", folder / "short-log.log", "AS")
    require(text == assembly and short == log[:-1], "Short diagnostic mismatch")
    failures["short_log"] = identity(short)
    drop(port, "FULL", "LOG")

    command(port, "create RETRY 32K")
    command(port, "create LOG 4K")
    boot.run("run NATIVE INPUT RETRY LOG")
    require(get(port, "RETRY", folder / "retry.s") == assembly and
            get(port, "LOG", folder / "retry.log") == log and
            get(port, "INPUT", folder / "retained.c") == padded and
            get(port, "ORIGINAL", folder / "original.s") == assembly, "Retry mismatch")
    failures["recovered"] = identity(assembly)
    drop(port, "INPUT", "RETRY", "LOG", "ORIGINAL")


def proof(boot, name, source, graph, answer, kind, *, keep=False):
    port, folder = boot.port, boot.folder / name
    folder.mkdir()
    (folder / "source.c").write_bytes(source)
    result = boot.record["builds"][name] = {"source": identity(source)}
    put(port, "SOURCE", source)
    asm, program = ("SAVED", "GOOD") if keep else ("ASM", "PROGRAM")
    for tool, src, dest, size, suffix in (
            ("NATIVE", "SOURCE", asm, "32K", "s"),
            ("AS", asm, "OBJ", "16K", "obj"),
            ("LD", "OBJ", program, "16K", "exe")):
        command(port, f"create {dest} {size}")
        command(port, "create LOG 4K")
        boot.run(f"run {tool} {src} {dest} LOG")
        blob = get(port, dest, folder / ("unit." + suffix))
        log = get(port, "LOG", folder / (tool + ".log"))
        result[suffix] = identity(blob)
        if tool == "NATIVE":
            result["evidence"] = log.decode()
            require(f"program_main expression={kind} frame=".encode() in log, "Wrong sum type")
            result["static_stack_bytes"] = check_frames(blob, graph)
            calls = re.findall(rb"(?m)^source-call program_main (\w+)\r$", log)
            require(sorted(calls) == sorted(graph[b"program_main"]), "Wrong source calls")
            usage = re.search(rb"source=(\d+) assembly=(\d+) peak_nodes=(\d+)\r\ncompiled\r\n$", log)
            require(usage and int(usage[1]) == len(source) and int(usage[2]) == len(blob)
                    and 0 < int(usage[3]) < 128, "Unexpected workspace measurements")
            result["peak_nodes"] = int(usage[3])
        elif tool == "AS":
            require(log == b"assembled\r\n", "Unexpected AS diagnostic")
            check_abi(blob)
        else:
            require(log == b"linked\r\n", "Unexpected LD diagnostic")
            check_program(blob, CPUS["x86_64"], name)
            program_stack(blob, result, name)
        if keep and src == asm:
            drop(port, "LOG")
        else:
            drop(port, src, "LOG")
    if name == "witness":
        drop(port, "NATIVE", "AS", "LD")
        listing = inventory(port, boot.record)
        require(listing.count(b" COMPLETE") == 1 and b"PROGRAM " in listing, "Dirty execution")
        result["before_run"] = listing.decode()
    boot.run(f"run {program}", proof_reply(answer))
    result["exit"] = answer
    if not keep:
        drop(port, program)
    return result


def layout_helper(boot):
    """Compile the real helper alone. The public-header caller still fails."""
    port, folder = boot.port, boot.folder / "glyph"
    source = charmap.HELPER.read_bytes()
    asm, log = translate(boot, folder, source, "GOOD")
    require(log.startswith(b"function glyph_column expression=unsigned frame=32 "
                           b"result=INTEGER argument=INTEGER helpers=0\r\n"), "Wrong helper frame")
    command(port, "create OBJ 16K")
    command(port, "create LOG 512")
    boot.run("run AS GOOD OBJ LOG")
    obj = get(port, "OBJ", folder / "unit.obj")
    require(get(port, "LOG", folder / "AS.log") == b"assembled\r\n", "Wrong AS log")
    drop(port, "LOG")
    charmap.check_helper(obj)
    # As for #23, host LLD uses the unchanged guest object. The independent
    # entry calls the helper with slots 3 and 39 and checks both answers.
    image = reference_image(folder, charmap.ENTRY)
    row = boot.record["layout_helper"] = dict(
        source=identity(source), s=identity(asm), obj=identity(obj), exe=identity(image),
        reference=identity(charmap.ENTRY.encode()), evidence=log.decode(), static_stack_bytes=48,
        refusals={})
    program_stack(image, row, "glyph")
    put(port, "PROGRAM", image)
    boot.run("run PROGRAM", proof_reply(79))
    for name, invalid, at, why in charmap.refusals():
        _, msg = translate(boot, folder / name, invalid, "BAD", why)
        require(msg == f"byte {at} - {why}\r\n".encode(), "Wrong refusal offset")
        row["refusals"][name] = dict(source=identity(invalid), diagnostic=msg.decode())
        drop(port, "BAD")
    put(port, "SOURCE", source)
    command(port, f"create SHORT {len(asm)-1}")
    command(port, "create LOG 512")
    boot.run("run NATIVE SOURCE SHORT LOG", ERROR)
    prefix = incomplete(port, "SHORT", folder / "short.s", "AS")
    msg = get(port, "LOG", folder / "short.log")
    require(prefix == asm[:-1] and msg == f"byte {len(source)} - output full\r\n".encode(),
            "Wrong short helper delivery")
    row["refusals"]["short"] = dict(prefix=identity(prefix), diagnostic=msg.decode())
    drop(port, "SHORT", "LOG")
    require(get(port, "SOURCE", folder / "retained.c") == source and
            get(port, "GOOD", folder / "retained.s") == asm and
            get(port, "OBJ", folder / "retained.obj") == obj and
            get(port, "PROGRAM", folder / "retained.exe") == image, "Changed prior products")
    boot.run("run PROGRAM", proof_reply(79))
    command(port, f"create RETRY {len(asm)}")
    command(port, "create LOG 512")
    boot.run("run NATIVE SOURCE RETRY LOG")
    require(get(port, "RETRY", folder / "retry.s") == asm and
            get(port, "LOG", folder / "retry.log") == log, "Changed exact-fit retry")
    drop(port, "GOOD", "OBJ", "PROGRAM", "SOURCE", "RETRY", "LOG")
    row["exit"] = row["recovered_exit"] = 79
    print("Exported CHARMAP helper passed with reference entry")


def run(machine, disk, folder, images, inputs, record):
    start = monotonic()
    compiler, witness, boundary = inputs
    with guest(*machine, disk, extra=STANDARD_VGA + trace_options(folder), evidence_dir=folder) as port:
        boot = Boot(port, folder, record)
        for name, image in images.items():
            put(port, name, image)
        boot.build("compiler", compiler, {name: name for name in images}, "NATIVE")
        drop(port, "CC")
        command(port, "run CC", "RUN refused No such buffer")
        record["stage0_cc_removed"] = True
        retry(boot, witness)
        external_calls(boot)
        require("compiler_stack" in record and "fixed_pair" in record, "Missing stack proof")
        layout_helper(boot)
        graph = {b"left": [], b"right": [], b"program_main": [b"left", b"right"]}
        for name, source, kind, answer in pairs():
            proof(boot, name, source, graph, answer, kind)
        record["arithmetic_cases"] = len(record["builds"]) - 1
        require(record["arithmetic_cases"] == 81, "Missing arithmetic cases")
        print("Arithmetic pairs passed", record["arithmetic_cases"])
        workspace_checks(boot, proof)
        header_checks(boot, proof)
        graph = {b"high": [], b"payload": [], b"receive": [], b"narrow": [],
                 b"program_main": [b"high", b"payload", b"receive", b"payload", b"narrow"]}
        proof(boot, "boundary", boundary, graph, 511255, "long")
        graph = {b"widen": [], b"bump": [], b"program_main": [b"widen", b"bump"]}
        proof(boot, "witness", witness, graph, ANSWER, "long")
        record["final"] = balanced(port, boot.initial, "native compiler")
        require(port.line(b"buffers") == boot.empty, "Buffers leaked")
    record["elapsed_ms"] = round((monotonic() - start) * 1000)
    print("Witness returned", ANSWER)


if __name__ == "__main__":
    qualify("compiler", "Native C23 first program", STAGE0, {"apple": TOOLS},
            {"witness": ANSWER, "boundary": 511255, "arithmetic_cases": 81,
             "external_calls": len(CALLS), "compiler_stack_bytes": 4080,
             "layout_helper_exit": 79}, sources, run)
