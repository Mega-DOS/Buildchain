"""compiler/filter_q35.py | Compile, collect and run FILTER on a fresh Q35 boot.

Check the complete command stream through execution before reading products.
See filter.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
from unittest.mock import patch

import compiler_stack
import filter_proof as proof
import stage0_source
from monitor.tools.artifacts import frame, upload
from test.compiler import COPY_SOURCE, artifact
from test.native_objects import TOOLS as ORDINARY
from test.q35.execution.check_compiler import ERROR, get, put
from test.q35.execution.check_streams import command
from test.q35.execution.check_toolchain import Boot, incomplete, inventory
from test.q35.execution.object_output import check_collection
from test.q35.execution.toolchain import balanced, drop, identity
from test.q35.startup.check_guest import require
from test.self_host import checkout, qualify
from test.toolchain import LOCK, TOOLS
from tools.qemu.q35 import STANDARD_VGA, guest

ROOT = proof.HERE.parent
# AS is the #24 tool. LD also supports #30. Check both complete manifests
# against the Apple build, including their own source and writer identities.
LINKER = dict(ORDINARY["LD"],
              source_sha256="18d5810bc945b2a84dcf86ba4bdc7e6944445cb74488cb4689b3023a029405fb",
              sha256="11ae5e7e65ae5d113079f6d6a31507103b33fcf78a180398bfa578679d3719ec")


def sources(build, record):
    record["compiler_revision"], record["compiler_dirty"] = checkout(ROOT)
    cc = stage0_source.source()
    copy = (build / "experiments/ccstream/copy.c").read_bytes()
    require(identity(copy)["sha256"] == COPY_SOURCE, "Unexpected COPY")
    record.update(compiler_source=identity(cc), copy_source=identity(copy))
    return cc, copy


def compile_steps(k):
    return [f"create {k}.S 2K", f"create {k}.CL 1K", f"run NATIVE {k}.C {k}.S {k}.CL",
            f"create {k}.O 1K", "create LOG 512", f"run AS {k}.S {k}.O LOG", "drop LOG"]


def execute(boot, name, inputs, commands):
    port = boot.port
    send = port.write
    expected = bytearray()
    path = boot.folder / (name + ".tx")
    with path.open("xb") as trace:
        def forward(data):
            send(data)
            trace.write(data)

        with patch.object(port, "write", forward):
            for key, data in inputs.items():
                put(port, key, data)
                expected += f"create {key} {len(data)}\r\nload {key}\r\n".encode() + frame(data)
            for line in commands:
                if line.startswith("run "):
                    boot.run(line)
                    expected += f"buffers\r\n{line}\r\nstatus\r\nstatus\r\n".encode()
                else:
                    command(port, line)
                    expected += line.encode() + b"\r\n"
    require(path.read_bytes() == expected, f"Unexpected serial traffic in {name}")
    boot.record["windows"][name] = dict(uploads={k: identity(v) for k, v in inputs.items()},
                                        trace=identity(expected), steps=commands)


def link(boot, name, order, step, objects):
    """Upload source and raw data only. Do not inspect objects until execution."""
    port, folder = boot.port, boot.folder
    keys = {"GOOD": "AH", "EDIT": "D", "RETRY": "R"}[name]
    inputs, commands = {}, []
    if name == "GOOD":
        inputs["S.S"] = proof.RUNTIME
        commands += ["create S.O 1383", "create LOG 512", "run AS S.S S.O LOG", "drop LOG", "drop S.S"]
    for k in keys:
        inputs[k+".C"] = proof.SOURCES["H" if k == "R" else k]
        commands += compile_steps(k)
    inputs["IN"] = proof.SAMPLE
    if name == "RETRY":
        # Keep all four older objects and both programs. Release the
        # assembler after its last run to fit 16 named buffers.
        commands.append("drop AS")
    commands += ["create PACK 2315", "objects PACK " + " ".join(k+".O" for k in order),
                 f"create {name} 2560", "create LOG 512", f"run LD PACK {name} LOG",
                 "drop LOG", "create OUT 3", f"run {name} IN OUT"]
    execute(boot, name, inputs, commands)
    output = get(port, "OUT", folder / (name+".out"))
    require(output == proof.answer(proof.SAMPLE, step), "Wrong binary result")
    require(get(port, "IN", folder / (name+".in")) == proof.SAMPLE, "Changed sample")
    drop(port, "IN", "OUT")
    for k in order:
        data = get(port, k+".O", folder / (name+"-"+k+".obj"))
        proof.check_object("H" if k == "R" else k, data)
        require(objects.setdefault(k, data) == data, "Previous object changed")
    for k in keys:
        src = get(port, k+".C", folder / (k+".c"))
        text = get(port, k+".S", folder / (k+".s"))
        log = get(port, k+".CL", folder / (k+".cc.log"))
        require(src == inputs[k+".C"] and text.startswith(b".role program\n.text\n"),
                "Wrong ordinary source or assembly")
        require(f"source={len(src)} assembly={len(text)} peak_nodes=".encode() in log
                and log.endswith(b"compiled\r\n"), "Wrong CC evidence")
        if k == "A":
            require(b"external transform byte=468 argument=unsigned char result=unsigned char\r\n" in log
                    and b"frame=64 " in log and b"peak_nodes=46\r\n" in log, "Wrong FILTER call")
        elif k == "R":
            require(text == (folder/"H.s").read_bytes() and log == (folder/"H.cc.log").read_bytes()
                    and objects["R"] == objects["H"], "Helper retry changed")
        boot.record["units"][k] = dict(source=identity(src), assembly=identity(text),
                                        object=identity(objects[k]), evidence=log.decode())
        drop(port, k+".C", k+".S", k+".CL")
    stream = get(port, "PACK", folder / (name+".mdl"))
    check_collection(stream, [objects[k] for k in order])
    image = get(port, name, folder / (name+".exe"))
    require(image == proof.expected_image(objects["S"], step), "Wrong linked FILTER image")
    boot.record["links"][name] = dict(order=order, stream=identity(stream), image=identity(image),
                                       sample=output.hex())
    drop(port, "PACK")


def transfer(boot, program, case, data, step):
    port = boot.port
    folder = boot.folder / case
    folder.mkdir()
    size = max(1, len(data))
    command(port, f"create INPUT {size}")
    upload(port, "INPUT", data)
    command(port, f"create OUTPUT {size}")
    row = boot.run(f"run {program} INPUT OUTPUT")
    original = get(port, "INPUT", folder / "input.bin")
    result = get(port, "OUTPUT", folder / "output.bin")
    require(original == data and result == proof.answer(data, step), f"Wrong transfer {case}")
    row.update(case=case, source=identity(data), output=identity(result))
    drop(port, "INPUT", "OUTPUT")


def check_exports(boot, runtime):
    """Reuse the actual entry object with an independent ordinary caller."""
    port, folder = boot.port, boot.folder
    execute(boot, "PROBE", {"P.S": proof.PROBE, "IN": proof.SAMPLE}, [
        "create P.O 650", "create LOG 512", "run AS P.S P.O LOG", "drop LOG",
        "create PACK 2049", "objects PACK P.O S.O", "create PROBE 2560",
        "create LOG 512", "run LD PACK PROBE LOG", "drop LOG",
        "create OUT 3", "run PROBE IN OUT"])
    require(get(port, "OUT", folder/"PROBE.out") == proof.SAMPLE and
            get(port, "P.S", folder/"P.s") == proof.PROBE, "RBX probe failed")
    probe = get(port, "P.O", folder/"P.obj")
    require(get(port, "S.O", folder/"PROBE-S.obj") == runtime, "Changed stream entry")
    stream = get(port, "PACK", folder/"PROBE.mdl")
    check_collection(stream, [probe, runtime])
    image = get(port, "PROBE", folder/"PROBE.exe")
    require(image == proof.probe_image(runtime, probe), "Wrong RBX probe link")
    boot.record["probe"] = dict(source=identity(proof.PROBE), object=identity(probe),
                                stream=identity(stream), image=identity(image))
    drop(port, "P.S", "P.O", "PACK", "OUT")

    # Between full-grant invocations exercise each missing role directly.
    command(port, "create EMPTY 1")
    boot.run("run PROBE - EMPTY", ERROR)
    require(not incomplete(port, "EMPTY", folder/"probe-absent.bin", "PROBE"),
            "Probe accepted absent input")
    drop(port, "EMPTY")
    boot.run("run PROBE IN -", "Running\r\nUser CS 33  exit 1")
    command(port, "create SHORT 2")
    boot.run("run PROBE IN SHORT", "Running\r\nOutput incomplete\r\nUser CS 33  exit 2")
    require(incomplete(port, "SHORT", folder/"probe-short.bin", "PROBE") == proof.SAMPLE[:2],
            "Probe lost short output")
    command(port, "create AGAIN 3")
    command(port, "create LOG 1")
    boot.run("run PROBE IN AGAIN LOG")
    require(get(port, "AGAIN", folder/"probe-retry.bin") == proof.SAMPLE and
            get(port, "IN", folder/"probe-input.bin") == proof.SAMPLE and
            not get(port, "LOG", folder/"probe-log.bin"), "Grants crossed roles or launches")
    drop(port, "IN", "AGAIN", "SHORT", "LOG", "PROBE")


def failures(boot):
    port, folder = boot.port, boot.folder
    for i, (source, at, why) in enumerate(proof.invalid()):
        case = folder / f"error-{i}"
        case.mkdir()
        put(port, "BAD", source)
        command(port, "create PARTIAL 2K")
        command(port, "create LOG 512")
        row = boot.run("run NATIVE BAD PARTIAL LOG", ERROR)
        message = get(port, "LOG", case / "diagnostic")
        require(message == f"byte {at} - {why}\r\n".encode(), f"Wrong location {message!r}")
        require(not incomplete(port, "PARTIAL", case / "partial.s", "AS")
                and get(port, "BAD", case / "input.c") == source, "Published a failed translation")
        row.update(source=identity(source), diagnostic=message.decode())
        drop(port, "BAD", "PARTIAL", "LOG")

    data = proof.BLOCK
    put(port, "IN", data)
    command(port, "create PRIOR 8K")
    boot.run("run GOOD IN PRIOR")
    command(port, f"create SHORT {len(data)-1}")
    row = boot.run("run EDIT IN SHORT", "Running\r\nOutput incomplete\r\nUser CS 33  exit 2")
    prefix = incomplete(port, "SHORT", folder / "short.bin", "GOOD")
    require(prefix == proof.answer(data[:-1], 2), "Wrong incomplete prefix")
    row["prefix"] = identity(prefix)
    command(port, f"create AGAIN {len(data)}")
    boot.run("run EDIT IN AGAIN")
    for k, expected in (("IN", data), ("PRIOR", proof.answer(data, 1)), ("AGAIN", proof.answer(data, 2))):
        require(get(port, k, folder / (k+".bin")) == expected, f"Changed {k} through retry")
    drop(port, "SHORT", "AGAIN", "PRIOR", "IN")
    command(port, "create EMPTY 1")
    boot.run("run GOOD - EMPTY", ERROR)
    require(not incomplete(port, "EMPTY", folder / "absent.bin", "GOOD"), "Missing input accepted")
    drop(port, "EMPTY")
    put(port, "IN", proof.SAMPLE)
    boot.run("run GOOD IN -", "Running\r\nUser CS 33  exit 1")
    drop(port, "IN")


def run(machine, disk, folder, images, inputs, record):
    cc, copy = inputs
    ordinary = {}
    for name, pin in (("AS", ORDINARY["AS"]), ("LD", LINKER)):
        ordinary[name], record["ordinary_"+name] = artifact(
            ROOT / ".build" / name.lower(), folder / ("ordinary-"+name),
            dict(pin, buildchain=record["compiler_revision"]))
    with guest(*machine, disk, extra=STANDARD_VGA, evidence_dir=folder) as port:
        boot = Boot(port, folder, record)
        for name, image in images.items():
            put(port, name, image)
        seeds = {k: k for k in images}
        boot.build("copy", copy, seeds, "COPY")
        transfer(boot, "COPY", "copy-all", bytes(range(256)), 0)
        drop(port, "COPY")
        native = boot.build("compiler", cc, seeds, "NATIVE")
        require(identity(native)["sha256"] == compiler_stack.IMAGE, "Unexpected production CC")
        drop(port, *seeds)
        command(port, "run CC", "RUN refused No such buffer")
        for name, image in ordinary.items():
            put(port, name, image)
        record.update(windows={}, units={}, links={})
        objects = {}
        link(boot, "GOOD", "SAH", 1, objects)
        check_exports(boot, objects["S"])
        link(boot, "EDIT", "SAD", 2, objects)
        for name, step in (("GOOD", 1), ("EDIT", 2)):
            for case, data in (("empty", b""), ("all", bytes(range(256))), ("block", proof.BLOCK)):
                transfer(boot, name, name+"-"+case, data, step)
        failures(boot)
        link(boot, "RETRY", "RAS", 1, objects)
        transfer(boot, "RETRY", "repaired", proof.BLOCK, 1)
        transfer(boot, "EDIT", "previous", proof.BLOCK, 2)
        for name in ("GOOD", "EDIT"):
            require(get(port, name, folder / (name+".retained")) ==
                    (folder / (name+".exe")).read_bytes(), "Lost earlier image")
        for key, data in objects.items():
            require(get(port, key+".O", folder / (key+".retained")) == data, "Lost earlier object")
        drop(port, "NATIVE", "LD", "GOOD", "EDIT", "RETRY", *(k+".O" for k in objects))
        record["final"] = balanced(port, boot.initial, "FILTER")
        require(inventory(port, record) == boot.empty, "Leaked FILTER buffers")
    print("FILTER", record["links"]["GOOD"]["sample"], record["links"]["EDIT"]["sample"],
          "retained, repaired and balanced")


if __name__ == "__main__":
    qualify("filter", "Production FILTER", LOCK["revision"], {"apple": TOOLS},
            {"samples": ["010e00", "020f01"]}, sources, run)
