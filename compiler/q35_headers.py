"""compiler/q35_headers.py | Native file boundaries, refusals and recovery.

See README.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
import enums
import headers as h
import parameters
import records
import storage
import style
from external import reference_image
from q35_calls import translate
from test.q35.execution.check_compiler import get, put
from test.q35.execution.check_streams import command
from test.q35.execution.compiler_output import proof_reply
from test.q35.execution.toolchain import drop, identity, program_stack
from test.q35.startup.check_guest import require
from tools.build.ports import ROOT


def recovery(boot, proof, folder, record, stream, graph, answer, kind, refusals):
    root = boot.folder / folder
    root.mkdir()
    saved = proof(boot, folder + "/client", stream, graph, answer, kind, keep=True)
    record["workspace_bytes"] = len(stream) + saved["s"]["bytes"]
    record["refusals"] = {}
    for name, source, expected in refusals:
        _, log = translate(boot, root / name, source, "BAD", expected)
        record["refusals"][name] = dict(source=identity(source), diagnostic=log.decode())
        drop(boot.port, "BAD")
    require(identity(get(boot.port, "SAVED", root / "retained.s")) == saved["s"] and
            identity(get(boot.port, "GOOD", root / "retained.exe")) == saved["exe"],
            "Header refusal damaged earlier products")
    boot.run("run GOOD", proof_reply(answer))
    retry = proof(boot, folder + "/retry", stream, graph, answer, kind)
    require(retry == saved, "Header retry changed products or evidence")
    drop(boot.port, "SAVED", "GOOD")
    record["recovered_exit"] = answer
    print(folder, "returned", answer, "before and after", len(record["refusals"]), "refusals")
    return saved


def parameter_checks(boot, proof, record):
    entries = parameters.prefix(ROOT)
    folder = "headers/parameters"
    client = recovery(boot, proof, folder, record, h.bundle(parameters.PROGRAM, entries),
                      parameters.GRAPH, parameters.ANSWER, "long", parameters.refusals(entries))
    require(client["static_stack_bytes"] == 192 and client["peak_nodes"] == 21,
            "Unexpected parameter client cost")

    # Translate and assemble the caller of the real prototype too. Its
    # external provider is not present in this guest. Check the same
    # caller that ran against Core's implementation in test_parameters.py.
    record["wrapper"] = wrapper(boot, folder, entries)


def wrapper(boot, folder, entries, source=parameters.WRAPPER):
    root = boot.folder / folder / "wrapper"
    stream = h.bundle(source, entries)
    asm, log = translate(boot, root, stream, "ASM")
    at = source.index(b"tui_init(")
    require(b"external tui_init byte=%d argument=record *,int,int,record *,unsigned long "
            b"result=bool\r\n" % at in log, "Wrong public parameter order")
    command(boot.port, "create OBJ 16K")
    command(boot.port, "create LOG 512")
    boot.run("run AS ASM OBJ LOG")
    obj = get(boot.port, "OBJ", root / "unit.obj")
    require(get(boot.port, "LOG", root / "AS.log") == b"assembled\r\n", "Wrong AS log")
    if source == parameters.WRAPPER:
        require(at == 109, "Changed parameter wrapper position")
        parameters.check_wrapper(asm, obj)
    else:
        require(at == 427, "Changed static caller position")
        storage.check_object(obj, True)
    drop(boot.port, "ASM", "OBJ", "LOG")
    return dict(source=identity(stream), s=identity(asm), obj=identity(obj), evidence=log.decode())


def style_checks(boot, record):
    """Use native CC and AS, then the existing external-call reference link."""
    root = boot.folder / "headers/style"
    root.mkdir()
    main, entries = h.public_files(ROOT)
    port = boot.port

    def assemble(folder, src, dest):
        stream = h.bundle(src, entries)
        asm, log = translate(boot, folder, stream, dest)
        command(port, "create OBJ 16K")
        command(port, "create LOG 512")
        boot.run(f"run AS {dest} OBJ LOG")
        obj = get(port, "OBJ", folder / "unit.obj")
        require(get(port, "LOG", folder / "AS.log") == b"assembled\r\n", "Wrong clear AS log")
        style.check_caller(src, log, obj)
        drop(port, "OBJ", "LOG")
        return dict(source=identity(stream), s=identity(asm), obj=identity(obj), evidence=log.decode(),
                    workspace_bytes=len(stream) + len(asm))

    record["prefix"] = assemble(root / "prefix", style.prefix(main), "ASM")
    drop(port, "ASM")
    record["wrapper"] = assemble(root / "wrapper", style.WRAPPER, "SAVED")
    image = reference_image(root / "wrapper", style.ENTRY)
    record.update(reference=identity(style.ENTRY.encode()), exe=identity(image), refusals={})
    program_stack(image, record, "clear_grid")
    put(port, "GOOD", image)
    boot.run("run GOOD", proof_reply(73))
    for name, source, expected in style.refusals(entries):
        _, log = translate(boot, root / name, source, "BAD", expected)
        record["refusals"][name] = dict(source=identity(source), diagnostic=log.decode())
        drop(port, "BAD")
    require(identity(get(port, "SAVED", root / "retained.s")) == record["wrapper"]["s"] and
            get(port, "GOOD", root / "retained.exe") == image, "Damaged saved clear caller")
    boot.run("run GOOD", proof_reply(73))
    retry = assemble(root / "retry", style.WRAPPER, "ASM")
    require(retry == record["wrapper"] and reference_image(root / "retry", style.ENTRY) == image,
            "Clear retry changed output")
    drop(port, "SAVED", "GOOD", "ASM")
    record.update(exit=73, recovered_exit=73, retry=retry)
    print("Clear wrapper returned 73 before and after", len(record["refusals"]), "refusals")


def header_checks(boot, proof):
    root = boot.folder / "headers"
    record = boot.record["headers"] = dict(inputs="fixture stream")
    first = len(boot.record["commands"])
    client = recovery(boot, proof, "headers", record, h.bundle(h.MAIN, h.INPUTS),
                      h.GRAPH, h.ANSWER, "long", (*h.refusals(), *h.public_inputs(ROOT)))
    require(client["static_stack_bytes"] == 80 and client["peak_nodes"] == 9,
            "Unexpected header client cost")
    record["splice"] = {}
    seven = recovery(boot, proof, "headers/splice", record["splice"], h.bundle(h.CORRECTED, h.RESULT),
                     {b"program_main": []}, 7, "int", h.splice_refusals())
    require(seven["static_stack_bytes"] == 16 and seven["peak_nodes"] == 2,
            "Unexpected corrected program cost")
    record["records"] = {}
    paper = recovery(boot, proof, "headers/records", record["records"],
                     h.bundle(records.CLIENT, records.public_prefix(ROOT)),
                     {b"program_main": []}, records.PAPER, "unsigned long", records.refusals())
    require(paper["static_stack_bytes"] == 96 and paper["peak_nodes"] == 57,
            "Unexpected public record client cost")
    record["parameters"] = {}
    parameter_checks(boot, proof, record["parameters"])
    _, entries = h.public_files(ROOT)
    full = record["enums"] = {}
    client = recovery(boot, proof, "headers/enums", full, h.bundle(enums.PROGRAM, entries),
                      enums.GRAPH, enums.ANSWER, "unsigned long", enums.refusals(entries))
    require(client["static_stack_bytes"] == 160 and client["peak_nodes"] == 37,
            "Unexpected full header client cost")
    full["wrapper"] = wrapper(boot, "headers/enums", entries)
    static = record["storage"] = {}
    source, entries = storage.caller(ROOT)
    client = recovery(boot, proof, "headers/storage", static, h.bundle(storage.PROGRAM, entries),
                      storage.GRAPH, storage.ANSWER, "long", storage.refusals())
    require(client["static_stack_bytes"] == 128 and client["peak_nodes"] == 31,
            "Unexpected storage client cost")
    product = root / "storage/client"
    storage.check_image((product / "unit.exe").read_bytes(), (product / "unit.obj").read_bytes())
    static["wrapper"] = wrapper(boot, "headers/storage", entries, source)
    record["style"] = {}
    style_checks(boot, record["style"])

    # The reviewed AS predates ordinary objects. Check the unmodified
    # production CC output against the earlier ordinary and FILTER bytes.
    caller = h.ordinary_caller()
    for name, source, digest in (
            ("ordinary", caller, "36ce7e9770f6780aa6d18af5e7899867b02bcd2fcd934024e8bc443dd9a704dd"),
            ("filter", (h.HERE / "filter.c").read_bytes(),
             "4388e7a2c13a2d1be3dfb976689e9e469ffb57872b0b0dbe38e7ffcaced21e6d"),
            ("transform", (h.HERE / "transform.c").read_bytes(),
             "50d5efe5845dc0c289527dba188f75698721f0558bc0d23abfcb8c4a4be4d0f1")):
        asm, log = translate(boot, root / name, source, "MARKED")
        require(asm.startswith(b".role program\n") and identity(asm)["sha256"] == digest,
                f"Changed {name} assembly")
        if name == "ordinary":
            at = caller.index(b"helper(40)")
            require(at == 8283 and b"external helper byte=%d " % at in log,
                    "Lost main file position after header")
        record[name] = dict(source=identity(source), s=identity(asm), evidence=log.decode())
        drop(boot.port, "MARKED")
    record["peak_pages"] = max(row["reservation_peak"] + row["buffer_bytes"] // 4096
                               for row in boot.record["commands"][first:])
