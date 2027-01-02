"""Run the cross-built production compiler with guest AS and LD on Q35.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
import argparse
import json
from pathlib import Path
import re
from tempfile import mkdtemp
from time import monotonic

from test.compiler import artifact
from test.q35.execution.check_compiler import ERROR, get, put
from test.q35.execution.check_native_copy import check_abi
from test.q35.execution.check_streams import command
from test.q35.execution.check_toolchain import Boot, incomplete, inventory
from test.q35.execution.compiler_output import proof_reply
from test.q35.execution.toolchain import balanced, drop, identity, program_stack
from test.q35.startup.check_guest import require
from test.regression import REPORTS, save
from test.self_host import checkout, prepare_machine
from test.toolchain import TOOLS
from tools.build.ports import CPUS, ROOT as CORE_ROOT, check_program
from tools.qemu.engine import PROFILES
from tools.qemu.q35 import STANDARD_VGA, guest

from guest_fixture import HEADER, HEADER_NAME, ROOT, ROOT_NAME, SEED_NAMES, source_frame

HERE = Path(__file__).resolve().parent
BUILDCHAIN = HERE.parent
STAGE0 = "9ab82c03c4db6270562156b416c1a30329f31939"
CORE_REVISION = "72b5b7b2ce191a27493be4907e4fa178615af94f"


def compiler_input(path, report_path, record):
    path = Path(path).resolve(strict=True)
    report_path = Path(report_path).resolve(strict=True)
    image = path.read_bytes()
    report_bytes = report_path.read_bytes()
    report = json.loads(report_bytes)
    revision, dirty = checkout(BUILDCHAIN)
    image_id = identity(image)
    expected_buildchain = {"revision": revision, "dirty": []}
    require(not dirty and report.get("buildchain") == expected_buildchain,
            "Guest compiler and observer require the same clean Buildchain revision")
    require(report["status"] == "published"
            and {key: report["pe"].get(key) for key in ("bytes", "sha256")} == image_id
            and {key: report["artifacts"]["CC.EXE"].get(key) for key in ("bytes", "sha256")}
                == image_id,
            "Guest compiler does not match its build report")
    require(Path(report["output"]).resolve(strict=True) == path,
            "Guest compiler is not the report's published output")
    target = report["target"]
    require(target["entry"] == "start" and target["adapter_entry"] == "program_main"
            and target["compiler_entry"] == "stream_main"
            and target["stack_bytes"] == 262144 and report["pe"]["stack_bytes"] == 262144
            and target["stream_bindings"] == ["have_input", "have_output", "have_log",
                                                  "read_byte", "write_byte", "write_log_byte"]
            and len(target["runtime_inputs"]) == 3 and not target["runtime_libraries"]
            and target["default_libraries"] is False,
            "Guest compiler report has an unsupported runtime boundary")
    check_program(image, CPUS["x86_64"], "GUESTCC")
    record["compiler_build"] = {
        "report": {"path": str(report_path), **identity(report_bytes)}, "image": image_id,
        "buildchain": report["buildchain"],
        "core": report["core"], "target": report["target"], "pe": report["pe"],
        "source_manifest": report["source_manifest"], "translation": report["translation"],
        "linux_repeat": report["linux_repeat"], "tools": report["tools"],
        "elapsed_ns": report["elapsed_ns"]}
    return image


def source_evidence(value, frame):
    header = HEADER % str(value).encode("ascii")
    name_at = len(ROOT) + len(b"\x1eH\n")
    header_at = name_at + len(HEADER_NAME.encode("ascii")) + 1
    return {
        "root": {"name": ROOT_NAME, "offset": 0, **identity(ROOT)},
        "header": {"name": HEADER_NAME, "name_offset": name_at, "offset": header_at,
                   **identity(header)},
        "frame": identity(frame),
    }


def build_program(boot, name, frame, answer, program_name):
    port = boot.port
    folder = boot.folder / name
    folder.mkdir()
    row = boot.record["builds"][name] = {
        "sources": source_evidence(answer, frame), "frame": identity(frame),
        "tools": boot.record["tools"], "upload_ms": put(port, "INPUT", frame)}
    command(port, "create ASSEMBLY 64K")
    command(port, "create CCLOG 4K")
    cc = boot.run("run GUESTCC INPUT ASSEMBLY CCLOG")
    assembly = get(port, "ASSEMBLY", folder / "unit.s")
    cc_log = get(port, "CCLOG", folder / "CC.log")
    require(b"function program_main " in cc_log and cc_log.endswith(b"compiled\r\n"),
            "Unexpected guest CC evidence")
    row.update(s=identity(assembly), cc_log=identity(cc_log), cc_evidence=cc_log.decode(),
               compiler_reservation_frames=cc["reservation_peak"])
    drop(port, "INPUT", "CCLOG")
    command(port, "create OBJECT 16K")
    command(port, "create ASLOG 512")
    boot.run("run AS ASSEMBLY OBJECT ASLOG")
    obj = get(port, "OBJECT", folder / "unit.obj")
    as_log = get(port, "ASLOG", folder / "AS.log")
    require(as_log == b"assembled\r\n", "Unexpected guest AS evidence")
    check_abi(obj)
    row.update(obj=identity(obj), as_log=as_log.decode())
    drop(port, "ASSEMBLY", "ASLOG")
    command(port, f"create {program_name} 16K")
    command(port, "create LDLOG 512")
    boot.run(f"run LD OBJECT {program_name} LDLOG")
    image = get(port, program_name, folder / "unit.exe")
    ld_log = get(port, "LDLOG", folder / "LD.log")
    require(ld_log == b"linked\r\n", "Unexpected guest LD evidence")
    check_program(image, CPUS["x86_64"], name)
    program_stack(image, row, name)
    row.update(exe=identity(image), ld_log=ld_log.decode())
    drop(port, "OBJECT", "LDLOG")
    boot.run(f"run {program_name}", proof_reply(answer))
    row["exit"] = answer
    return row, (frame, cc_log, assembly, obj, image)


def run(machine, disk, folder, images, record):
    started = monotonic()
    guest_record = record["guest_results"] = {"builds": {}}
    with guest(*machine, disk, extra=STANDARD_VGA, evidence_dir=folder) as port:
        boot = Boot(port, folder, guest_record)
        for name, image in images.items():
            guest_record.setdefault("uploads", {})[name] = put(port, name, image)
        listing = inventory(port, guest_record)
        names = re.findall(rb"^(\w+) +\d+ +\d+ +COMPLETE", listing, re.M)
        require(sorted(names) == sorted(name.encode() for name in SEED_NAMES),
                f"Unexpected guest seed inventory {listing!r}")
        record["seed"]["guest_inventory"] = listing.decode()
        guest_record["tools"] = {name: identity(image) for name, image in images.items()}

        first, products = build_program(boot, "answer-41", source_frame(41), 41, "PROGRAM41")
        build_program(boot, "answer-42", source_frame(42), 42, "PROGRAM42")
        boot.run("run PROGRAM41", proof_reply(41))
        first["retained_after_edit"] = True

        missing = source_frame(41, include=False)
        failures = guest_record["failures"] = {
            "missing_header": {"frame": identity(missing), "upload_ms": put(port, "INPUT", missing)}}
        command(port, "create BADASM 64K")
        command(port, "create BADLOG 4K")
        boot.run("run GUESTCC INPUT BADASM BADLOG", ERROR)
        empty = incomplete(port, "BADASM", folder / "missing.s", "AS")
        diagnostic = get(port, "BADLOG", folder / "missing.log")
        missing_input = get(port, "INPUT", folder / "missing.input")
        require(not empty and diagnostic == b"byte 0 - missing header\r\n"
                and missing_input == missing,
                f"Missing header produced unexpected output {empty!r}, {diagnostic!r}")
        failures["missing_header"].update(input=identity(missing_input), assembly=identity(empty),
                                          diagnostic=diagnostic.decode())
        drop(port, "INPUT", "BADASM", "BADLOG")
        boot.run("run PROGRAM41", proof_reply(41))
        boot.run("run PROGRAM42", proof_reply(42))

        frame, _, original_assembly, _, _ = products
        short = failures["short_output"] = {"frame": identity(frame),
                                             "upload_ms": put(port, "INPUT", frame)}
        command(port, f"create SHORT {len(original_assembly) - 1}")
        command(port, "create SHORTLOG 4K")
        boot.run("run GUESTCC INPUT SHORT SHORTLOG", ERROR)
        prefix = incomplete(port, "SHORT", folder / "short.s", "AS")
        short_log = get(port, "SHORTLOG", folder / "short.log")
        require(prefix == original_assembly[:-1]
                and short_log == f"byte {len(frame)} - output full\r\n".encode(),
                "One-byte-short compiler output did not preserve the exact prefix")
        short_input = get(port, "INPUT", folder / "short.input")
        require(short_input == frame,
                "One-byte-short translation changed its input")
        short.update(input=identity(short_input), prefix=identity(prefix),
                     diagnostic=short_log.decode())
        drop(port, "INPUT", "SHORT", "SHORTLOG")
        boot.run("run PROGRAM41", proof_reply(41))
        boot.run("run PROGRAM42", proof_reply(42))

        retry, retry_products = build_program(
            boot, "answer-41-retry", source_frame(41), 41, "PROGRAMRETRY")
        require(retry_products == products, "Clean retry changed guest CC/AS/LD products")
        retry["reproduced"] = True
        for name, image in images.items():
            require(get(port, name, folder / (name + ".retained")) == image,
                    f"{name} changed during guest builds")
        drop(port, "PROGRAM41", "PROGRAM42", "PROGRAMRETRY", *images)
        guest_record["final"] = balanced(port, boot.initial, "guest compiler seed")
        require(port.line(b"buffers") == boot.empty, "Guest compiler seed leaked buffers")
    guest_record["elapsed_ms"] = round((monotonic() - started) * 1000)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed-buildchain", required=True, type=Path)
    parser.add_argument("--compiler", required=True, type=Path)
    parser.add_argument("--compiler-report", required=True, type=Path)
    parser.add_argument("--evidence-root", type=Path, default=REPORTS)
    parser.add_argument("--engine-profile", choices=tuple(PROFILES), default="qemu10")
    parser.add_argument("--qemu")
    parser.add_argument("--resources")
    parser.add_argument("--code")
    parser.add_argument("--vars")
    args = parser.parse_args()
    args.evidence_root.mkdir(parents=True, exist_ok=True)
    folder = Path(mkdtemp(prefix="compiler-guest-", dir=args.evidence_root)).resolve()
    print("Mega-DOS production compiler seed evidence", folder, flush=True)
    record = {"suite": "Mega-DOS production compiler seed", "engine_profile": args.engine_profile,
              "seed": {}, "expected": {"first": 41, "edited": 42, "retry": 41},
              "separation": {
                  "off_box": ["validate Linux fixed point", "translate full compiler",
                              "assemble start/compiler/guest_stream with Clang",
                              "link and wrap GUESTCC with LLD and Core"],
                  "on_box": ["run GUESTCC on root.c plus answer.h", "run imported AS",
                             "run imported LD", "execute and retain guest programs"]}}
    try:
        current, dirty = checkout(BUILDCHAIN)
        require(not dirty, "Guest qualification requires a clean Buildchain checkout")
        record.update(buildchain={"revision": current, "dirty": []})
        core_revision, core_dirty = checkout(CORE_ROOT)
        require(not core_dirty and core_revision == CORE_REVISION,
                f"Guest qualification requires clean Core {CORE_REVISION}")
        record.update(core={"path": str(Path(CORE_ROOT).resolve()), "revision": core_revision,
                            "dirty": False})
        seed = args.seed_buildchain.resolve()
        require(checkout(seed) == (STAGE0, False), "Expected clean reviewed Stage 0 seed checkout")
        record["seed"]["buildchain"] = {"path": str(seed), "revision": STAGE0, "dirty": False}
        images = {"GUESTCC": compiler_input(args.compiler, args.compiler_report, record)}
        require(record["compiler_build"]["core"]["revision"] == core_revision,
                "Guest compiler and observer require the same Core revision")
        for name in SEED_NAMES[1:]:
            pin = TOOLS[name]
            images[name], record["seed"][name] = artifact(
                seed / ".build" / pin["experiment"], folder / name, pin)
        record["seed"]["GUESTCC"] = record["compiler_build"]["image"]
        machine, disk = prepare_machine(args, folder, record)
        save(folder, record, "pending")
        run(machine, disk, folder, images, record)
    except Exception as exc:
        save(folder, dict(record, error=str(exc)), "failed")
        raise
    save(folder, record, "passed")
    print("Mega-DOS production compiler seed passed")


if __name__ == "__main__":
    main()
