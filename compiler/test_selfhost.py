"""Check and qualify the Linux self-host pipeline.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
import hashlib
import json
import os
import shlex
import shutil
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


HOSTED_HEADERS = (
    "cc.c", "profile_full.h", "full/preamble.inc", "host_limits.h", "host_state.h",
    "full/state.inc", "full/streamhead.inc", "host_put.h", "full/streams.inc",
    "full/tokens.inc", "host_headers.h", "full/headers.inc", "host_preprocessor.h",
    "full/preprocessor.inc", "full/names.inc", "parts/integers.inc", "full/nodes.inc",
    "host_recordstate.h", "full/records.inc", "host_enum.h", "host_enumstore.h",
    "full/enums.inc", "full/locals.inc", "full/storage.inc", "full/parameters.inc",
    "full/statements.inc", "full/parser.inc", "full/amd64.inc", "full/functions.inc",
    "full/translate.inc",
)


class SelfhostChecks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="selfhost build ")
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.output = self.folder / "CC"
        self.output.write_bytes(b"previous compiler\n")
        self.output.chmod(0o751)

    def build(self, *options, status=0):
        result = subprocess.run(
            [sys.executable, "-B", DRIVER, "build", *options, "-o", self.output],
            capture_output=True, timeout=120,
            env={**os.environ, "CPATH": str(self.folder), "CCC_OVERRIDE_OPTIONS": "+-E"},
        )
        self.assertEqual(result.returncode, status, result.stderr)
        work = Path(os.fsdecode(result.stdout.strip()))
        self.assertEqual(work.parent, self.folder)
        report = json.loads((work / "report.json").read_text())
        self.assertEqual(report["status"], "failed" if status else "published")
        for name, artifact in report["artifacts"].items():
            data = (work / name).read_bytes()
            self.assertEqual(artifact["bytes"], len(data))
            self.assertEqual(artifact["sha256"], hashlib.sha256(data).hexdigest())
        return work, report

    def test_compiler_candidate_passes_before_publication(self):
        before = self.output.stat()
        work, report = self.build()
        self.assertNotEqual(self.output.stat().st_ino, before.st_ino)
        self.assertEqual(self.output.stat().st_mode, before.st_mode)
        self.assertEqual(self.output.read_bytes(), (work / "image").read_bytes())
        root = (HERE / "selfhost.c").read_bytes()
        self.assertEqual((work / "compiler.source").read_bytes(), root)
        headers = report["translation"]["headers"]
        self.assertEqual(tuple(Path(header["path"]).relative_to(HERE).as_posix()
                               for header in headers), HOSTED_HEADERS)
        capture = (work / "compiler.headers").read_bytes()
        offset = len(root)
        for header in headers:
            self.assertEqual(header["source_offset"], offset)
            data = capture[header["offset"]: header["offset"] + header["bytes"]]
            self.assertEqual(data, Path(header["path"]).read_bytes())
            self.assertEqual(hashlib.sha256(data).hexdigest(), header["sha256"])
            offset += len(data)
        self.assertEqual(report["translation"]["requirements"]["source_bytes"], offset)

        stages = {stage["stage"]: stage for stage in report["stages"]}
        self.assertIn(str(HERE / "linux_cc.c"), stages["compile seed"]["argv"])
        sources = {item["path"] for item in stages["compile seed"]["dependencies"]}
        self.assertIn(str(HERE / "cc.c"), sources)
        self.assertIn(str(HERE / "profile_full.h"), sources)
        self.assertNotIn(str(HERE / "selfhost.c"), sources)
        seed = stages["translate compiler"]["argv"]
        self.assertEqual(seed[0], str(work / "seed"))
        self.assertEqual(seed[seed.index("--source") + 1], str(HERE / "selfhost.c"))
        self.assertNotIn("--preprocess", seed)
        self.assertEqual(stages["assemble compiler"]["inputs"], [str(work / "compiler.elf.s")])
        self.assertEqual(stages["compile stream adapter"]["inputs"], [str(selfhost.ADAPTER)])
        self.assertEqual(stages["link compiler"]["inputs"],
                         [str(work / "compiler.o"), str(work / "system.o")])
        self.assertEqual(report["artifacts"]["compiler.raw.s"]["producer"], "translate compiler")
        self.assertEqual(report["artifacts"]["compiler.o"]["producer"], "assemble compiler")
        self.assertEqual(report["artifacts"]["image"]["producer"], "link compiler")
        self.assertFalse(list(work.glob("*.i")))

        checks = report["qualification"]
        self.assertEqual(checks["status"], "passed")
        self.assertEqual(checks["translator"]["path"], str(work / "image"))
        self.assertEqual(checks["translator"]["sha256"], report["artifacts"]["image"]["sha256"])
        translations = [row for row in report["stages"] if row["stage"].startswith("translate witness")]
        self.assertEqual([row["returncode"] for row in translations], [0, 0, 1, 0])
        for row in translations:
            self.assertEqual(row["translator"], checks["translator"])
            self.assertEqual(row["argv"][0], str(work / "image"))
            self.assertNotIn("--source", row["argv"])
        runs = [row for row in report["stages"] if row["stage"].startswith("run witness")]
        self.assertEqual([row["returncode"] for row in runs], [41, 42, 42, 42])
        self.assertEqual((work / "witness-malformed.cc.log").read_bytes(),
                         b"header value.h byte 48 - expected identifier\r\n")
        self.assertEqual(runs[1]["executable"]["sha256"], runs[2]["executable"]["sha256"])
        self.assertEqual(report["stages"][-1]["stage"], "publish")
        self.assertEqual(len(checks["reproduced"]), 6)
        for pair in checks["reproduced"]:
            self.assertEqual((work / pair["original"]).read_bytes(),
                             (work / pair["restored"]).read_bytes())
        check_witness_changes(self, self.folder, self.output)

        repeat, repeated = self.build("--seed", work / "seed")
        self.assertNotEqual(repeat, work)
        self.assertEqual(repeated["input_compiler"]["sha256"], report["artifacts"]["seed"]["sha256"])
        self.assertNotIn("compile seed", [stage["stage"] for stage in repeated["stages"]])
        self.assertFalse((repeat / "seed.o").exists())
        for name in ("compiler.raw.s", "compiler.elf.s", "compiler.o", "system.o", "image"):
            self.assertEqual((repeat / name).read_bytes(), (work / name).read_bytes())

    def test_small_seed_failure_retains_the_published_compiler(self):
        seed = self.folder / "narrow"
        subprocess.run([*selfhost.host.command(os.environ.get("CLANG", "clang"), seed),
                        "-DCC_HOST_OBJECTS=128", "-DCC_HOST_STORAGE=786432"],
                       check=True, env=selfhost.host.clang_environment())
        before = self.output.stat()
        work, report = self.build("--seed", seed, status=1)
        self.assertEqual(self.output.read_bytes(), b"previous compiler\n")
        self.assertEqual(self.output.stat().st_ino, before.st_ino)
        self.assertEqual(self.output.stat().st_mode, before.st_mode)
        self.assertEqual(report["stages"][-1]["stage"], "translate compiler")
        self.assertEqual(report["stages"][-1]["returncode"], 1)
        self.assertEqual((work / "compiler.raw.s").read_bytes(), b"")
        self.assertEqual((work / "compiler.cc.log").read_bytes(),
                         os.fsencode(HERE / "full/state.inc") + b":90 - storage limit\r\n")
        self.assertFalse((work / "compiler.o").exists())
        self.assertFalse((work / "system.o").exists())
        self.assertFalse((work / "image").exists())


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


class EvidenceChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix="audit seed ")
        cls.addClassCleanup(temp.cleanup)
        cls.seed = Path(temp.name) / "CC"
        subprocess.run(selfhost.host.command(os.environ.get("CLANG", "clang"), cls.seed),
                       check=True, env=selfhost.host.clang_environment())

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="audit check ")
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.source = self.folder / "program.c"
        self.source.write_bytes(b"static unsigned reserve[100000];"
                                b"long stream_main(void){return reserve[99999];}")

    def compile(self, output, *options, driver=DRIVER, env=None):
        return subprocess.run([sys.executable, "-B", driver, "compile", "--compiler",
                               self.seed, *options, "-o", output, self.source],
                              capture_output=True, timeout=120, env=env)

    def test_output_must_not_replace_a_tool_or_its_target(self):
        for name in ("clang", "as", "ld", "size"):
            with self.subTest(tool=name):
                binary = self.folder / (name + ".real")
                wrapper = self.folder / name
                binary.write_text(f"#!/bin/sh\nexec {shlex.quote(shutil.which(name))} \"$@\"\n")
                binary.chmod(0o755)
                wrapper.symlink_to(binary)
                saved = binary.read_bytes()
                env = {**os.environ, "PATH": str(self.folder) + os.pathsep + os.environ["PATH"]}
                result = self.compile(binary, "--clang", self.folder / "clang", env=env)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(b"publication aliases an input", result.stderr)
                self.assertEqual(binary.read_bytes(), saved)

    def test_ambiguous_clang_dependency_paths_preserve_output(self):
        output = self.folder / "image"
        output.write_bytes(b"saved")
        for name in ("with\ttab", "with\\backslash"):
            with self.subTest(name=name):
                checkout = self.folder / name
                driver = checkout / "compiler" / "selfhost.py"
                driver.parent.mkdir(parents=True)
                for file in ("selfhost.py", "linux.py", "host.py"):
                    shutil.copy2(HERE / file, driver.parent / file)
                adapter = checkout / "experiments/ld/bootstrap_host.c"
                adapter.parent.mkdir(parents=True)
                shutil.copy2(selfhost.ADAPTER, adapter)
                result = self.compile(output, driver=driver)
                self.assertEqual(result.returncode, 1)
                self.assertIn(b"ambiguous Clang dependency path", result.stderr)
                self.assertEqual(output.read_bytes(), b"saved")

    def test_clang_header_cannot_alias_a_normalized_dependency(self):
        # Clang writes the literal backslash in -H, but rewrites it to a
        # slash in -MD. A second file at that path must not supply the hash.
        other = self.folder / "nested" / "value.h"
        other.parent.mkdir()
        other.write_bytes(b"#define VALUE 0\n")
        for name in ("nested\\value.h", "nested\tvalue.h"):
            with self.subTest(name=name):
                (self.folder / name).write_bytes(b"#define VALUE 42\n")
                self.source.write_text(f'#include "{name}"\nint answer(void){{return VALUE;}}')
                audit = selfhost.Audit(self.folder, self.folder / "published", "header test")
                clang = audit.tool("clang", os.environ.get("CLANG", "clang"), b"clang version",
                                   (selfhost.host.NO_DEFAULT_CONFIG, "--version"))
                with self.assertRaisesRegex(ValueError, "ambiguous Clang dependency path"):
                    selfhost.clang_object(audit, clang, "header test", self.source, "header")

    def test_link_inventory_identifies_an_extracted_archive_member(self):
        audit = selfhost.Audit(self.folder, self.folder / "published", "archive test")
        clang = audit.tool("clang", os.environ.get("CLANG", "clang"), b"clang version",
                           (selfhost.host.NO_DEFAULT_CONFIG, "--version"))
        linker = audit.tool("ld", "ld", b"GNU ld")
        self.source.write_text("int helper(void); int main(void){return helper();}")
        helper = self.folder / "helper.c"
        helper.write_text("int helper(void){return 42;}")
        main = selfhost.clang_object(audit, clang, "main", self.source, "main")
        member = selfhost.clang_object(audit, clang, "helper", helper, "helper")
        archive = self.folder / "helpers.a"
        subprocess.run(["ar", "rcs", archive, member], check=True, timeout=30)
        selfhost.link(audit, clang, linker, "test", "program", main, archive)
        linked = next(stage for stage in audit.report["stages"] if stage["stage"] == "link test")
        extracted = [row for row in linked["linker_inputs"] if "member" in row]
        self.assertEqual(len(extracted), 1)
        self.assertEqual(extracted[0]["sha256"], hashlib.sha256(archive.read_bytes()).hexdigest())
        self.assertEqual(extracted[0]["member"], {"name": member.name,
                                                  "bytes": member.stat().st_size,
                                                  "sha256": hashlib.sha256(member.read_bytes()).hexdigest()})

    def test_duplicate_archive_member_names_are_refused(self):
        audit = selfhost.Audit(self.folder, self.folder / "published", "archive test")
        clang = audit.tool("clang", os.environ.get("CLANG", "clang"), b"clang version",
                           (selfhost.host.NO_DEFAULT_CONFIG, "--version"))
        linker = audit.tool("ld", "ld", b"GNU ld")
        self.source.write_text("int helper(void); int main(void){return helper();}")
        main = selfhost.clang_object(audit, clang, "main", self.source, "main")
        members = []
        for directory, definition in (("first", "int irrelevant(void){return 1;}"),
                                      ("second", "int helper(void){return 42;}")):
            root = self.folder / directory
            root.mkdir()
            source = root / "member.c"
            source.write_text(definition)
            member = root / "member.o"
            subprocess.run([clang, selfhost.host.NO_DEFAULT_CONFIG, *selfhost.host.CFLAGS,
                            "-c", source, "-o", member], check=True, timeout=30)
            members.append(member)
        archive = self.folder / "members.a"
        subprocess.run(["ar", "qc", archive, *members], check=True, timeout=30)
        subprocess.run(["ranlib", archive], check=True, timeout=30)
        with self.assertRaisesRegex(ValueError, "ambiguous archive member"):
            selfhost.link(audit, clang, linker, "test", "program", main, archive)

    def test_path_qualified_archive_member_uses_its_full_name(self):
        audit = selfhost.Audit(self.folder, self.folder / "published", "archive test")
        clang = audit.tool("clang", os.environ.get("CLANG", "clang"), b"clang version",
                           (selfhost.host.NO_DEFAULT_CONFIG, "--version"))
        linker = audit.tool("ld", "ld", b"GNU ld")
        self.source.write_text("int helper(void); int main(void){return helper();}")
        main = selfhost.clang_object(audit, clang, "main", self.source, "main")
        nested = self.folder / "directory-more-than-fifteen" / "member.o"
        nested.parent.mkdir()
        decoy = self.folder / "member.o"
        for output, definition in ((nested, "int helper(void){return 42;}"),
                                   (decoy, "int irrelevant(void){return 1;}")):
            source = output.with_suffix(".c")
            source.write_text(definition)
            subprocess.run([clang, selfhost.host.NO_DEFAULT_CONFIG, *selfhost.host.CFLAGS,
                            "-c", source, "-o", output], check=True, timeout=30)
        archive = self.folder / "qualified.a"
        subprocess.run(["ar", "rcsP", archive, nested.relative_to(self.folder), decoy.name],
                       cwd=self.folder, check=True, timeout=30)
        selfhost.link(audit, clang, linker, "test", "program", main, archive)
        linked = next(stage for stage in audit.report["stages"] if stage["stage"] == "link test")
        extracted = [row for row in linked["linker_inputs"] if "member" in row]
        self.assertEqual(len(extracted), 1)
        self.assertEqual(extracted[0]["member"]["name"], nested.relative_to(self.folder).as_posix())
        self.assertEqual(extracted[0]["member"]["sha256"],
                         hashlib.sha256(nested.read_bytes()).hexdigest())

    def test_section_charges_and_timing_are_from_the_generated_files(self):
        result = self.compile(self.folder / "program")
        self.assertEqual(result.returncode, 0, result.stderr)
        work = Path(os.fsdecode(result.stdout.strip()))
        report = json.loads((work / "report.json").read_text())
        requirements = report["translation"]["requirements"]
        self.assertEqual(requirements["bss_bytes"], 400000)
        self.assertEqual(requirements["object_bytes"], (work / "program.o").stat().st_size)
        self.assertEqual(requirements["image_bytes"], (work / "image").stat().st_size)
        self.assertGreaterEqual(report["elf_files"]["image"]["sections"][".bss"], 400000)
        self.assertEqual(report["elf_files"]["program.o"]["sections"][".bss"], 400000)
        for stage in report["stages"]:
            self.assertGreater(stage["elapsed_ns"], 0)
        self.assertGreaterEqual(report["elapsed_ns"], sum(s["elapsed_ns"] for s in report["stages"]))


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
