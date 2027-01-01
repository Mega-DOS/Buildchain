"""compiler/q35_workspace.py | Check charged guest translations beyond 8 KiB.

Use fresh monitor destinations while the saved assembly and program stay
live. See README.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
import ordinary
from q35_calls import translate
from test.q35.execution.check_compiler import ERROR, get, put
from test.q35.execution.check_native_copy import charge
from test.q35.execution.check_streams import command
from test.q35.execution.check_toolchain import incomplete
from test.q35.execution.compiler_output import proof_reply
from test.q35.execution.toolchain import drop, identity
from test.q35.startup.check_guest import require
from tools.build.ports import ROOT
import workspace as ws


def tui_sources():
    # Probe the actual Core inputs unchanged. The ASCII gate precedes parsing.
    for path in ("tui/lib/tui.c", "tui/lib/field.c", "executive/include/public/md/executive/tui.h",
                 "tui/test/tui_client.c", "executive/test/tui_second.c"):
        source = (ROOT / path).read_bytes()
        if path.endswith("_client.c") or path.endswith("_second.c"):
            at = next(i for i, value in enumerate(source) if value >= 128)
            why = "invalid byte"
        else:
            at = source.index(b"#")
            why = "expected type"
        yield path.split("/")[-1], source, at, why


def refusals(boot, root, text, results):
    port = boot.port
    for name, source, offset, why in (*ws.refusals(), *tui_sources()):
        _, message = translate(boot, root / name, source, "BAD", why)
        require(message == f"byte {offset} - {why}\r\n".encode(), f"Wrong position in {name}")
        results[name] = dict(source=identity(source), diagnostic=message.decode())
        drop(port, "BAD")

    source = ws.fit()
    put(port, "SOURCE", source)
    command(port, f"create SHORT {len(text)-1}")
    command(port, "create LOG 512")
    boot.run("run NATIVE SOURCE SHORT LOG", ERROR)
    prefix = incomplete(port, "SHORT", root / "short.s", "AS")
    message = get(port, "LOG", root / "short.log")
    require(prefix == text[:-1] and message == b"byte %d - output full\r\n" % len(source),
            "Expected the last byte to fail during delivery")
    results["short"] = dict(prefix=identity(prefix), diagnostic=message.decode())
    drop(port, "SOURCE", "SHORT", "LOG")


def workspace_checks(boot, proof):
    root = boot.folder / "workspace"
    root.mkdir()
    record = boot.record["workspace"] = dict(owner="compiler maintainer",
                                             source_target=ws.TARGET, capacity=ws.SPACE)
    native = charge((boot.folder / "compiler/unit.exe").read_bytes())
    first = len(boot.record["commands"])

    def build(name, groups, source, keep=False):
        index = len(boot.record["commands"])
        row = proof(boot, "workspace/" + name, source, ws.graph(groups), ws.answer(groups),
                    "long", keep=keep)
        text = (root / name / "unit.s").read_bytes()
        ws.check_code(groups, text)
        run = boot.record["commands"][index]
        live = len(source) + len(text)
        require(live <= ws.SPACE and row["peak_nodes"] == 64 and run["reservation_peak"] == native,
                "Unexpected workspace or frame use")
        row.update(workspace_bytes=live, spare_bytes=ws.SPACE-live, signatures=groups+1,
                   log_bytes=len(row["evidence"]), source_delta=len(source)-ws.TARGET,
                   review_due=len(source) > ws.TARGET, native_frames=native,
                   buffer_bytes=run["buffer_bytes"])
        return tuple(row[key] for key in ("s", "obj", "exe"))

    products = {}
    for groups, source in ws.cases():
        result = build(str(len(source)), groups, source)
        require(result == products.setdefault(groups, result),
                "Equivalent inputs generated different programs")

    # Check the ordinary directive separately. The reviewed seed AS/LD
    # execute the unmarked single unit. They predate counted objects.
    large = ws.inventory(12)
    text = (root / str(len(large)) / "unit.s").read_bytes()
    marked, _ = translate(boot, root / "ordinary", ordinary.REQUEST + large, "MARKED")
    require(marked == b".role program\n" + text, "Ordinary request changed the program")
    record["ordinary"] = identity(marked)
    drop(boot.port, "MARKED")

    source = ws.late_call(ordinary.REQUEST, ordinary.CALLER)
    at = source.index(b"helper(40)")
    caller, log = translate(boot, root / "caller", source, "CALLER")
    require(at > ws.TARGET and b"external helper byte=%d argument=long result=long\r\n" % at in log
            and caller.startswith(b".role program\n") and caller.count(b" call helper\n") == 1,
            "Lost physical call position or role")
    record["external_byte"] = at
    drop(boot.port, "CALLER")

    fit = ws.fit()
    saved = build("fit", 12, fit, keep=True)
    require(len(fit) + len(text) == ws.SPACE and saved == products[12], "Wrong exact fit")
    record["refusals"] = {}
    refusals(boot, root, text, record["refusals"])
    require(get(boot.port, "SAVED", root / "retained.s") == text and
            identity(get(boot.port, "GOOD", root / "retained.exe")) == saved[2],
            "Workspace refusal changed prior products")
    boot.run("run GOOD", proof_reply(ws.answer(12)))
    retry = build("retry", 12, fit)
    require(retry == saved and (root / "retry/NATIVE.log").read_bytes() ==
            (root / "fit/NATIVE.log").read_bytes(), "Workspace retry changed products")
    drop(boot.port, "GOOD", "SAVED")
    commands = boot.record["commands"][first:]
    for row in commands:
        require(row["buffer_bytes"] % 4096 == 0, "Partial monitor page")
        row["simultaneous_pages"] = row["reservation_peak"] + row["buffer_bytes"] // 4096
    record["peak_pages"] = max(row["simultaneous_pages"] for row in commands)
    print("Workspace exact fit, refusal and retry passed", len(fit), "+", len(text))
