"""compiler/q35_stack.py | Observe NATIVE's own RSP and charge its stack.

The ordinary compiler is unchanged during tracing. Only the two subsequent
pressure fixtures change the PE stack fields. See README.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
from struct import pack, unpack_from

from compiler_stack import (DEPTH, ENTRY, IMAGE, TEXT_BYTES, compiler_bound, fixed_pair,
                            nested_call, nested_refusal, read_trace)
from test.assembly_frames import check_frames
from test.q35.execution.check_compiler import ABORT, ERROR, OK, get, put
from test.q35.execution.check_native_copy import charge
from test.q35.execution.check_stack import PAGE, frames
from test.q35.execution.check_streams import command
from test.q35.execution.check_toolchain import incomplete, inventory, reservation_peak
from test.q35.execution.toolchain import balanced, drop, identity
from test.q35.startup.check_frames import pressure
from test.q35.startup.check_guest import require
from tools.build.program import PE_OFFSET


def trace_options(folder):
    # Log only the code of this compiler and only while the
    # observer enables CPU records. No chaining between translation blocks.
    return ("-dfilter", f"{ENTRY:#x}..{ENTRY+TEXT_BYTES-1:#x}", "-D", str(folder / "compiler.trace"))


def check_fixed_pair():
    """Core's independent checker must also reject an out-of-frame slot."""
    graph = {b"leaf": [], b"program_main": [b"leaf"]}
    fit = fixed_pair(16352)
    result = dict(fit_bytes=check_frames(fit, graph), refusals=[])
    require(result["fit_bytes"] == 16384, "Wrong exact fixed-frame stack")
    for bad, why in ((fixed_pair(16368), "exceeds LD's default stack"),
                     (fit.replace(b"-16352(", b"-16353("), "Slot beyond")):
        try:
            check_frames(bad, graph)
        except ValueError as error:
            require(why in str(error), f"Unexpected frame refusal {error}")
            result["refusals"].append(str(error))
        else:
            raise ValueError("Accepted unsafe fixed-frame pair")
    return result


def observe(boot, folder, row, top, reserve, case, dest):
    port = boot.port
    refused = case == "over"
    source = nested_refusal(DEPTH + 1) if refused else nested_call(DEPTH)
    (folder / (case + ".c")).write_bytes(source)
    put(port, "INPUT", source)
    command(port, f"create {dest} 4K")
    command(port, "create LOG 4K")
    path = boot.folder / "compiler.trace"
    offset = path.stat().st_size if path.exists() else 0
    require(not port.hmp("log cpu,nochain"), "Cannot start CPU log")
    try:
        boot.run(f"run NATIVE INPUT {dest} LOG", ERROR if refused else OK)
    finally:
        require(not port.hmp("log none"), "Cannot stop CPU log")
    with path.open("rb") as stream:
        stream.seek(offset)
        data = stream.read()
    sample = row[case] = read_trace(data, top, reserve)
    # The first call arrives after 384 bytes and its own return address.
    # Each nested expression and atom pair consumes another 80 + 64.
    require(sample["expression_entries"] == [392 + 144*i for i in range(DEPTH + refused)],
            "Missing or unexpected compiler call depth")
    sample.update(offset=offset, trace=identity(data), source=identity(source))
    log = get(port, "LOG", folder / (case + ".log"))
    sample["diagnostic"] = log.decode()
    require(get(port, "INPUT", folder / (case + "-retained.c")) == source, "Changed compiler input")
    if refused:
        require(log == b"byte 68 - nesting limit\r\n" and
                not incomplete(port, dest, folder / "rejected.s", "AS"), "Wrong nesting refusal")
        drop(port, dest)
        output = b""
    else:
        output = get(port, dest, folder / "fit.s")
        require(output.count(b" call f\n") == 1 and log.endswith(b"compiled\r\n"),
                "Deep translation failed")
        sample["assembly"] = identity(output)
    drop(port, "INPUT", "LOG")
    return output, log


def page_boundary(boot, folder, row, image, output, log):
    """Leave exactly enough frames for a compiler with one stack page."""
    port = boot.port
    field = PE_OFFSET + 24 + 72
    for name, size in (("TIGHT", PAGE), ("TALL", PAGE*2)):
        variant = image[:field] + pack("<QQ", size, size) + image[field+16:]
        (folder / (name + ".exe")).write_bytes(variant)
        row[name] = dict(image=identity(variant), stack_bytes=size, frames=charge(variant))
        put(port, name, variant)
    cost = row["TIGHT"]["frames"]
    require(row["TALL"]["frames"] == cost+1, "Expected one more stack page")

    # BREAK pins the exact reservation. Hold the remaining free frames,
    # then abort to give just that reservation back to the allocator.
    source = nested_call(DEPTH)
    put(port, "PAD", source.ljust(8192))
    command(port, "create PARTIAL 4K")
    command(port, "create ABORTLOG 4K")
    inventory(port, boot.record, row)
    port.write(b"run TIGHT PAD PARTIAL ABORTLOG\r\n")
    port.expect(b"Running\r\n")
    require(port.send_break() == b"BREAK  suspended\r\n*", "Missed compact compiler")
    live = frames(port)
    require(live.owned == cost == reservation_peak(port, live.peak), "Unexpected compiler charge")
    row["suspended"] = live._asdict()
    pressure(port, b"frames", live.free)
    require(not frames(port).free, "Spare frames under pressure")
    command(port, "abort", ABORT)
    prefix = incomplete(port, "PARTIAL", folder / "abort.s", "AS")
    require(output.startswith(prefix) and not incomplete(port, "ABORTLOG", folder / "abort.log", "AS"),
            "Unexpected abort output")
    drop(port, "PAD", "PARTIAL", "ABORTLOG")
    put(port, "INPUT", source)
    command(port, "create FRESH 4K")
    command(port, "create LOG 4K")
    idle = frames(port)
    require(idle.free == cost and idle.owned == live.free, "Wrong exact-fit reservation")
    row["available"] = idle._asdict()
    before = inventory(port, boot.record)
    row["refusal"] = command(port, "run TALL INPUT FRESH LOG", "Running\r\nLaunch refused")
    require(port.line(b"buffers") == before and frames(port) == idle,
            "Stack shortage changed buffers or ownership")
    row["fit_reply"] = command(port, "run TIGHT INPUT FRESH LOG", OK)
    require(frames(port) == idle and reservation_peak(port, idle.peak) == cost,
            "Wrong compact compiler balance")
    pressure(port, b"release", live.free)
    row["after"] = balanced(port, boot.initial, "stack pressure")
    require(get(port, "FRESH", folder / "compact.s") == output and
            get(port, "LOG", folder / "compact.log") == log, "Compact result changed")
    drop(port, "TIGHT", "FRESH", "LOG")
    for tool in ("TALL", "NATIVE"):
        command(port, "create RETRY 4K")
        command(port, "create LOG 4K")
        retry = boot.run(f"run {tool} INPUT RETRY LOG")
        require(get(port, "RETRY", folder / (tool + ".s")) == output and
                get(port, "LOG", folder / (tool + ".log")) == log, "Stack retry changed")
        row[tool + "_retry_frames"] = retry["reservation_peak"]
        drop(port, "RETRY", "LOG")
    require(row["TALL_retry_frames"] == cost+1 and row["NATIVE_retry_frames"] == charge(image),
            "Wrong retry reservations")
    require(get(port, "INPUT", folder / "input.c") == source and
            get(port, "SAVED", folder / "saved.s") == output, "Input or saved output changed")
    drop(port, "INPUT", "TALL", "SAVED")


def compiler_stack(boot):
    boot.record["fixed_pair"] = check_fixed_pair()
    folder = boot.folder / "stack"
    folder.mkdir()
    image = (boot.folder / "compiler/unit.exe").read_bytes()
    assembly = (boot.folder / "compiler/unit.s").read_bytes()
    require(identity(image)["sha256"] == IMAGE, "Changed NATIVE image needs stack review")
    opt = PE_OFFSET + 24
    base, = unpack_from("<Q", image, opt+24)
    size, = unpack_from("<I", image, opt+56)
    reserve, commit = unpack_from("<QQ", image, opt+72)
    # One launch record and one absent guard follow the image.
    top = base + size + 2*PAGE + reserve
    require(reserve == commit == 16384 and base+PAGE == ENTRY, "Unexpected NATIVE layout")
    bound = compiler_bound(assembly, PAGE)
    row = boot.record["compiler_stack"] = dict(static_bytes=bound, reserve_bytes=reserve)
    output, log = observe(boot, folder, row, top, reserve, "fit", "SAVED")
    observe(boot, folder, row, top, reserve, "over", "BAD")
    # On refusal, the last '(' reaches take, next, raw_next, trivia and peek
    # (32 + 48 + 32 + 48 + 32) below 384 + 24 * 144 bytes.
    require(row["fit"]["observed_bytes"] == bound and row["over"]["observed_bytes"] == 4032,
            "Compiler RSP disagrees with reviewed bound")
    row["pressure"] = {}
    page_boundary(boot, folder, row["pressure"], image, output, log)
    require(get(boot.port, "NATIVE", folder / "original.exe") == image, "Changed compiler")
    print("Compiler stack reached", bound, "bytes, exact page charge and refusal passed")
