"""Check and qualify the Linux self-host pipeline.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import selfhost


HERE = Path(__file__).resolve().parent
DRIVER = HERE / "selfhost.py"
WITNESS = (b"#pragma megados role program\n"
           b'#include "value.h"\n#include "value.h"\n'
           b"long stream_main(void) { return VALUE; }\n")
HEADER = b"#ifndef VALUE_H\n#define VALUE_H 1\n#define VALUE %s\n#endif\n"


class SelfhostChecks(unittest.TestCase):
    def test_exact_named_source_refusal_retains_the_published_compiler(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "CC"
            output.write_bytes(b"previous compiler\n")
            output.chmod(0o751)
            before = output.stat()
            result = subprocess.run(
                [sys.executable, "-B", DRIVER, "build", "-o", output],
                capture_output=True, timeout=120,
                env={**os.environ, "CPATH": temp, "CCC_OVERRIDE_OPTIONS": "+-E"},
            )
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertEqual(output.read_bytes(), b"previous compiler\n")
            self.assertEqual(output.stat().st_ino, before.st_ino)
            self.assertEqual(output.stat().st_mode, before.st_mode)

            work = Path(os.fsdecode(result.stdout.strip()))
            self.assertEqual(work.parent, output.parent)
            report = json.loads((work / "report.json").read_text())
            self.assertEqual(report["status"], "failed")
            self.assertEqual(report["stages"][-1]["stage"], "translate compiler")
            self.assertEqual(report["stages"][-1]["returncode"], 1)
            self.assertNotIn("--preprocess", report["stages"][-1]["argv"])
            self.assertEqual((work / "compiler.raw.s").read_bytes(), b"")
            self.assertEqual((work / "compiler.cc.log").read_bytes(),
                             os.fsencode(HERE / "profile_full.h") +
                             b":11 - unsupported directive\r\n")
            self.assertEqual((work / "compiler.source").read_bytes(),
                             (HERE / "selfhost.c").read_bytes())
            headers = report["translation"]["headers"]
            self.assertEqual([Path(header["path"]).relative_to(HERE).as_posix()
                              for header in headers],
                             ["cc.c", "profile_full.h", "full/preamble.inc"])
            capture = (work / "compiler.headers").read_bytes()
            for header in headers:
                data = capture[header["offset"]: header["offset"] + header["bytes"]]
                self.assertEqual(data, Path(header["path"]).read_bytes())
                self.assertEqual(hashlib.sha256(data).hexdigest(), header["sha256"])

            stages = {stage["stage"]: stage for stage in report["stages"]}
            self.assertEqual(set(stages) - {"identify clang", "identify as", "identify ld"},
                             {"compile seed", "link seed", "translate compiler"})
            self.assertIn(str(HERE / "linux_cc.c"), stages["compile seed"]["argv"])
            self.assertEqual(stages["translate compiler"]["argv"][0], str(work / "seed"))
            self.assertFalse((work / "compiler.o").exists())
            self.assertFalse((work / "system.o").exists())
            self.assertFalse((work / "image").exists())
            sources = {item["path"] for item in stages["compile seed"]["dependencies"]}
            self.assertIn(str(HERE / "cc.c"), sources)
            self.assertIn(str(HERE / "profile_full.h"), sources)
            self.assertNotIn(str(HERE / "selfhost.c"), sources)
            self.assertEqual(report["artifacts"]["compiler.raw.s"]["producer"], "translate compiler")
            for name, artifact in report["artifacts"].items():
                data = (work / name).read_bytes()
                self.assertEqual(artifact["bytes"], len(data))
                self.assertEqual(artifact["sha256"], hashlib.sha256(data).hexdigest())

            repeat = subprocess.run(
                [sys.executable, "-B", DRIVER, "build", "--seed", work / "seed", "-o", output],
                capture_output=True, timeout=120,
            )
            self.assertEqual(repeat.returncode, 1, repeat.stderr)
            repeat_work = Path(os.fsdecode(repeat.stdout.strip()))
            self.assertNotEqual(repeat_work, work)
            repeat_report = json.loads((repeat_work / "report.json").read_text())
            self.assertEqual(repeat_report["input_compiler"]["sha256"],
                             report["artifacts"]["seed"]["sha256"])
            self.assertEqual([stage["stage"] for stage in repeat_report["stages"]][-2:],
                             ["import seed", "translate compiler"])
            self.assertFalse((repeat_work / "seed.o").exists())
            self.assertEqual(output.stat().st_ino, before.st_ino)


def check_witness_changes(test, folder, compiler):
    source = folder / "witness.c"
    header = folder / "value.h"
    output = folder / "witness"
    source.write_bytes(WITNESS)
    command = [sys.executable, "-B", DRIVER, "compile", "--compiler", compiler,
               "--header", "value.h", header, "-o", output, source]

    def translate(value, status):
        payload = HEADER % value
        header.write_bytes(payload)
        result = subprocess.run(command, capture_output=True, timeout=120)
        test.assertEqual(result.returncode, status, result.stderr)
        work = Path(os.fsdecode(result.stdout.strip()))
        root_and_headers = WITNESS + b"\x1eH\nvalue.h\n" + payload + b"\x1e"
        test.assertEqual((work / "program.frame").read_bytes(), root_and_headers)
        report = json.loads((work / "report.json").read_text())
        test.assertEqual(report["input_compiler"]["sha256"],
                         hashlib.sha256(compiler.read_bytes()).hexdigest())
        translate_stage = next(stage for stage in report["stages"]
                               if stage["stage"] == "translate program")
        test.assertEqual(translate_stage["argv"][0], str(work / "candidate"))
        test.assertNotIn("--source", translate_stage["argv"])
        if status:
            test.assertTrue((work / "program.cc.log").read_bytes().startswith(b"header value.h "))
            test.assertEqual(report["status"], "failed")
        else:
            test.assertEqual(report["status"], "published")
            test.assertEqual(report["artifacts"]["program.o"]["producer"], "assemble program")
            test.assertEqual(report["artifacts"]["system.o"]["producer"], "compile stream adapter")
            test.assertEqual(report["artifacts"]["image"]["producer"], "link program")
        return work

    def answer(expected):
        execution = subprocess.run([output, "0", "0"], capture_output=True, timeout=10)
        test.assertEqual((execution.returncode, execution.stdout, execution.stderr),
                         (expected, b"", b""))

    first = translate(b"41", 0)
    answer(41)
    saved = output.read_bytes()
    second = translate(b"42", 0)
    answer(42)
    edited = output.read_bytes()
    test.assertNotEqual(saved, edited)
    before = output.stat()
    translate(b")", 1)
    test.assertEqual(output.read_bytes(), edited)
    test.assertEqual(output.stat().st_ino, before.st_ino)
    answer(42)
    for value, expected, original, image in ((b"42", 42, second, edited),
                                             (b"41", 41, first, saved)):
        retry = translate(value, 0)
        answer(expected)
        test.assertEqual(output.read_bytes(), image)
        for name in ("program.frame", "program.raw.s", "program.elf.s", "program.o",
                     "system.o", "image"):
            test.assertEqual((retry / name).read_bytes(), (original / name).read_bytes())



class WitnessChecks(unittest.TestCase):
    def test_publication_gate_uses_the_exact_staged_compiler(self):
        with tempfile.TemporaryDirectory(prefix="selfhost gate ") as temp:
            folder = Path(temp)
            seed = folder / "stand-in"
            subprocess.run([sys.executable, "-B", HERE / "host.py", "-o", seed,
                            "--clang", os.environ.get("CLANG", "clang")], check=True, timeout=120)
            audit = selfhost.Audit(folder, folder / "published", "stand-in test")
            clang = audit.tool("clang", os.environ.get("CLANG", "clang"), b"clang version",
                               (selfhost.host.NO_DEFAULT_CONFIG, "--version"))
            assembler = audit.tool("as", "as", b"GNU assembler")
            linker = audit.tool("ld", "ld", b"GNU ld")
            system = selfhost.clang_object(audit, clang, "stream adapter", selfhost.ADAPTER, "system")
            selfhost.qualify_compiler(audit, clang, assembler, linker, system, seed)
            audit.finish()
            report = json.loads((folder / "report.json").read_text())
            checks = report["qualification"]
            self.assertEqual(checks["status"], "passed")
            self.assertEqual(checks["translator"]["path"], str(seed))
            self.assertEqual(checks["translator"]["sha256"], hashlib.sha256(seed.read_bytes()).hexdigest())
            translations = [stage for stage in report["stages"]
                            if stage["stage"].startswith("translate witness")]
            self.assertEqual([stage["returncode"] for stage in translations], [0, 0, 1, 0])
            for stage in translations:
                self.assertEqual(stage["argv"][0], str(seed))
                self.assertEqual(stage["translator"], checks["translator"])
                self.assertNotIn("--source", stage["argv"])
            executions = [stage for stage in report["stages"] if stage["stage"].startswith("run witness")]
            self.assertEqual([stage["returncode"] for stage in executions], [41, 42, 42, 42])
            self.assertFalse((folder / "published").exists())

    def test_framed_witness_edit_refusal_and_retry_with_named_seed(self):
        with tempfile.TemporaryDirectory(prefix="selfhost checks ") as temp:
            folder = Path(temp)
            seed = folder / "named-cc"
            subprocess.run([sys.executable, "-B", HERE / "host.py", "-o", seed,
                            "--clang", os.environ.get("CLANG", "clang")], check=True, timeout=120)
            check_witness_changes(self, folder, seed)


if __name__ == "__main__":
    unittest.main()
