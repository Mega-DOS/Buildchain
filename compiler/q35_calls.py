"""Observe a guest caller and AS, a host reference link and guest execution.

See compiler/README.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
import re

from external import CALLS, inspect_call, limits, reference_image, refusals
from q35_stack import compiler_stack
from workspace import SPACE
from test.assembly_frames import check_frames
from test.q35.execution.check_compiler import ERROR, get, put
from test.q35.execution.check_streams import command
from test.q35.execution.check_toolchain import incomplete
from test.q35.execution.compiler_output import proof_reply
from test.q35.execution.toolchain import drop, identity, program_stack
from test.q35.startup.check_guest import require


def translate(boot, folder, source, dest, refusal=None):
    port = boot.port
    folder.mkdir()
    (folder / "source.c").write_bytes(source)
    put(port, "SOURCE", source)
    command(port, f"create {dest} 32K")
    command(port, "create LOG 4K")
    line = f"run NATIVE SOURCE {dest} LOG"
    if refusal:
        boot.run(line, ERROR)
        require(not incomplete(port, dest, folder / "rejected.s", "AS"), "Partial assembly")
        asm = b""
    else:
        boot.run(line)
        asm = get(port, dest, folder / "unit.s")
    log = get(port, "LOG", folder / "NATIVE.log")
    if refusal:
        if isinstance(refusal, bytes):
            require(log == refusal, f"Expected {refusal!r}, received {log!r}")
        else:
            require(re.fullmatch(rb"byte \d+ - " + refusal.encode() + rb"\r\n", log),
                    f"Expected {refusal}, received {log!r}")
        require(get(port, "SOURCE", folder / "retained.c") == source, "Changed input")
    else:
        usage = re.search(rb"source=(\d+) assembly=(\d+) peak_nodes=(\d+)\r\ncompiled\r\n$", log)
        require(usage and int(usage[1]) == len(source) and int(usage[2]) == len(asm)
                and 0 < int(usage[3]) < 128, "Wrong translation measurements")
    drop(port, "SOURCE", "LOG")
    return asm, log


def boundaries(boot, folder, record):
    """Try fresh outputs while the original assembly and program stay live."""
    for label, source, at, why in refusals():
        _, log = translate(boot, folder / label, source, "BAD", why)
        require(log == f"byte {at} - {why}\r\n".encode(), "Wrong source location")
        record[label] = {"source": identity(source), "diagnostic": log.decode()}
        drop(boot.port, "BAD")
    for why, fit, refused in limits():
        name = why.replace(" ", "-")
        asm, log = translate(boot, folder / (name + "-fit"), fit, "FIT")
        if why == "workspace full":
            require(len(fit) + len(asm) == SPACE, "Shared workspace did not fill")
        if why == "assembly limit":
            require(len(asm) == 32768, "Did not fill assembly workspace")
        if why == "IR limit":
            require(b"peak_nodes=127\r\n" in log, "Did not fill IR workspace")
        _, message = translate(boot, folder / (name + "-over"), refused, "BAD", why)
        require(get(boot.port, "FIT", folder / (name + "-retained.s")) == asm,
                "Refusal changed prior assembly")
        record[name] = {"fit": identity(fit), "assembly": identity(asm), "evidence": log.decode(),
                        "refused": identity(refused), "diagnostic": message.decode()}
        drop(boot.port, "FIT", "BAD")
        if why == "IR limit":
            # The 128th node converts the call result after consuming '}'.
            at = refused.rindex(b"f(")
            require(message == f"byte {at} - IR limit\r\n".encode(), "Wrong return conversion site")
            retry = translate(boot, folder / "IR-retry", fit, "RETRY")
            require(retry == (asm, log), "IR retry changed output")
            record[name]["retry"] = identity(retry[0])
            drop(boot.port, "RETRY")


def external_calls(boot):
    port = boot.port
    calls = boot.record["external_calls"] = {}
    for name, case in CALLS.items():
        folder = boot.folder / ("call-" + name)
        source = case.source()
        asm, log = translate(boot, folder, source, "ASM")
        at = source.rindex(b"reference")
        arg = case.parameter if case.value else "none"
        evidence = (f"source-call program_main reference\r\n"
                    f"external reference byte={at} argument={arg} result={case.result}\r\n")
        require(log.startswith(evidence.encode()) and log.count(b"source-call ") == 1
                and b"frame=16 result=INTEGER argument=none helpers=0\r\n" in log,
                f"Wrong external call evidence {log!r}")
        # Check both real frames and all direct slot accesses, excluding
        # the entry stub which starts aligned and calls without a frame.
        callee = case.callee().encode()
        stack = check_frames(callee[callee.index(b"reference:"):] + b"\n" + asm,
                             {b"reference": [], b"program_main": [b"reference"]})
        require(stack == 48, "Unexpected reference call stack")
        command(port, "create OBJ 16K")
        command(port, "create LOG 512")
        boot.run("run AS ASM OBJ LOG")
        obj = get(port, "OBJ", folder / "unit.obj")
        require(get(port, "LOG", folder / "AS.log") == b"assembled\r\n", "Wrong AS log")
        drop(port, "OBJ", "LOG")
        row = calls[name] = dict(source=identity(source), s=identity(asm), obj=identity(obj),
                                 evidence=log.decode(), static_stack_bytes=stack,
                                 reference=identity(callee), rel32_offset=inspect_call(obj))
        # This is deliberately outside the guest LD qualification. Only
        # the final PE is uploaded. LLD takes AS's original object bytes.
        image = reference_image(folder, callee.decode())
        row.update(exe=identity(image), reference_obj=identity((folder / "reference.obj").read_bytes()))
        program_stack(image, row, name)
        put(port, "PROGRAM", image)
        boot.run("run PROGRAM", proof_reply(case.answer()))
        row["exit"] = case.answer() % (1 << 64)
        if name == "i32":
            boot.record["external_boundaries"] = {}
            boundaries(boot, folder, boot.record["external_boundaries"])
            compiler_stack(boot)
            require(get(port, "ASM", folder / "retained.s") == asm and
                    get(port, "PROGRAM", folder / "retained.exe") == image,
                    "Refusal damaged prior output")
            boot.run("run PROGRAM", proof_reply(case.answer()))
            row["recovered"] = identity(image)
        drop(port, "ASM", "PROGRAM")
    print("External calls passed", len(calls))
