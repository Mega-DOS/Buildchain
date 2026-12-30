"""Build compiler/cc.c on Q35, remove CC, then compile and run original C.

See compiler/README.md for the Core and Stage 0 revisions.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
from pathlib import Path
import re
from time import monotonic

from cases import pairs
from external import CALLS
from q35_calls import external_calls
from q35_stack import trace_options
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
    return [(HERE / name).read_bytes() for name in ("cc.c", "witness.c", "boundary.c")]


def retry(boot, source):
    """Use the longest legal source so BREAK can reach the compiler in flight."""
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


def proof(boot, name, source, graph, answer, kind):
    port, folder = boot.port, boot.folder / name
    folder.mkdir()
    (folder / "source.c").write_bytes(source)
    result = boot.record["builds"][name] = {"source": identity(source)}
    put(port, "SOURCE", source)
    for tool, src, dest, size, suffix in (
            ("NATIVE", "SOURCE", "ASM", "32K", "s"),
            ("AS", "ASM", "OBJ", "16K", "obj"),
            ("LD", "OBJ", "PROGRAM", "16K", "exe")):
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
        drop(port, src, "LOG")
    if name == "witness":
        drop(port, "NATIVE", "AS", "LD")
        listing = inventory(port, boot.record)
        require(listing.count(b" COMPLETE") == 1 and b"PROGRAM " in listing, "Dirty execution")
        result["before_run"] = listing.decode()
    boot.run("run PROGRAM", proof_reply(answer))
    result["exit"] = answer
    drop(port, "PROGRAM")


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
        graph = {b"left": [], b"right": [], b"program_main": [b"left", b"right"]}
        for name, source, kind, answer in pairs():
            proof(boot, name, source, graph, answer, kind)
        record["arithmetic_cases"] = len(record["builds"]) - 1
        require(record["arithmetic_cases"] == 81, "Missing arithmetic cases")
        print("Arithmetic pairs passed", record["arithmetic_cases"])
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
             "external_calls": len(CALLS), "compiler_stack_bytes": 3872}, sources, run)
