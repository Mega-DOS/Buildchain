"""Exercise counted-source self-rebuilds through their Linux commands.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
COMPILER_PRODUCTS = ("compiler.raw.s", "compiler.elf.s", "compiler.o", "image")
FIXED_POINT_FILES = ("compiler.sources", "compiler.frame", "compiler.cc.log", "system.o",
                     *COMPILER_PRODUCTS)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class RebuildChecks(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="counted rebuild #$ ")
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        bootstrap = self.folder / "initial build" / "CC"
        result = self.run_driver("selfhost.py", "build", "-o", bootstrap)
        work = Path(os.fsdecode(result.stdout.strip()))
        initial = json.loads((work / "report.json").read_text())
        self.source = self.folder / "raw sources #$"
        self.source.mkdir()
        self.source_files = ["selfhost.c", *(Path(row["path"]).relative_to(HERE).as_posix()
                              for row in initial["translation"]["headers"])]
        for name in self.source_files:
            path = self.source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(HERE / name, path)
        self.first = self.folder / "counted CC"
        self.support = self.folder / "fixed stream.o"
        shutil.copy2(bootstrap, self.first)
        shutil.copy2(work / "system.o", self.support)
        shutil.rmtree(bootstrap.parent)
        self.assertFalse(work.exists())

    def run_driver(self, script, *arguments, expected=0):
        result = subprocess.run([sys.executable, "-B", HERE / script, *arguments],
                                cwd=self.folder, capture_output=True, timeout=120,
                                env={**os.environ, "CPATH": str(self.folder),
                                     "CCC_OVERRIDE_OPTIONS": "+-E"})
        self.assertEqual(result.returncode, expected, result.stderr)
        return result

    def rebuild(self, compiler, output, *options, expected=0):
        result = self.run_driver("rebuild.py", "--compiler", compiler,
                                 "--source-dir", self.source,
                                 "--stream-object", self.support, *options, "-o", output,
                                 expected=expected)
        work = Path(os.fsdecode(result.stdout.strip()))
        self.assertEqual(work.parent, output.parent)
        report = json.loads((work / "report.json").read_text())
        self.assertEqual(report["status"], "failed" if expected else "published")
        return work, report, result

    def test_two_generations_compile_exact_original_inputs(self):
        second = self.folder / "generation 2" / "CC"
        third = self.folder / "generation 3" / "CC"
        first_identity = digest(self.first)
        second_work, second_report, _ = self.rebuild(self.first, second)
        second_evidence = {name: (second_work / name).read_bytes() for name in FIXED_POINT_FILES}
        shutil.rmtree(second_work)
        self.first.unlink()
        self.assertEqual(list(second.parent.iterdir()), [second])
        third_work, third_report, _ = self.rebuild(second, third)
        self.assertFalse(second_work.exists())
        self.assertFalse(self.first.exists())
        for name, original in second_evidence.items():
            self.assertEqual((third_work / name).read_bytes(), original, name)
        self.assertEqual(second.read_bytes(), third.read_bytes())
        self.assertEqual(second_report["input_compiler"]["sha256"], first_identity)
        self.assertEqual(third_report["input_compiler"]["sha256"], digest(second))
        self.assertEqual(third_report["input_compiler"]["path"], str(second))
        self.assertEqual(third_report["artifacts"]["candidate"]["producer"], "import candidate")
        self.assertEqual(third_report["artifacts"]["candidate"]["sha256"], digest(second))

        self.assertEqual(third_report["initial_directory"], [])
        manifest = third_report["source_manifest"]
        self.assertEqual((third_work / "compiler.sources").read_text().splitlines(), self.source_files)
        self.assertEqual(manifest["sha256"], digest(third_work / "compiler.sources"))
        translation = third_report["translation"]
        frame = (third_work / translation["frame"]).read_bytes()
        root = (self.source / "selfhost.c").read_bytes()
        self.assertTrue(frame.startswith(root + b"\x1eH\n"))
        self.assertEqual(translation["root"]["sha256"], digest(self.source / "selfhost.c"))
        self.assertEqual([row["name"] for row in translation["headers"]], self.source_files[1:])
        cursor = len(root) + 3
        for header in translation["headers"]:
            prefix = header["name"].encode("ascii") + b"\n"
            data = (self.source / header["name"]).read_bytes()
            self.assertEqual(frame[cursor:cursor + len(prefix)], prefix)
            cursor += len(prefix)
            self.assertEqual(header["offset"], cursor)
            self.assertEqual(header["sha256"], digest(self.source / header["name"]))
            self.assertEqual(frame[cursor:cursor + header["bytes"] + 1], data + b"\x1e")
            cursor += header["bytes"] + 1
        self.assertEqual(len(frame), cursor)
        self.assertEqual(third_report["qualification"]["status"], "passed")
        self.assertEqual(third_report["qualification"]["translator"]["sha256"], digest(third))
        stages = {row["stage"]: row for row in third_report["stages"]}
        self.assertEqual(stages["run witness-41"]["returncode"], 41)
        self.assertEqual(stages["run witness-42"]["returncode"], 42)
        self.assertEqual(stages["translate compiler"]["argv"],
                         [str(third_work / "candidate"), "2097152", "262144"])
        self.assertEqual(stages["translate compiler"]["translator"]["sha256"], digest(second))
        self.assertEqual(stages["link compiler"]["inputs"],
                         [str(third_work / "compiler.o"), str(third_work / "system.o")])
        self.assertFalse(any(name.startswith("compile ") for name in stages))
        self.assertEqual(third_report["artifacts"]["system.o"]["sha256"], digest(self.support))
        self.assertGreater(third_report["elf_files"]["image"]["sections"][".bss"], 4000000)
        self.assertGreater(stages["translate compiler"]["elapsed_ns"], 0)
        self.assertGreater(third_report["elapsed_ns"], 0)
        self.assertGreater(translation["requirements"]["bss_bytes"], 4000000)
        self.assertEqual(translation["requirements"]["image_bytes"], third.stat().st_size)
        link_inputs = {row["path"]: row["sha256"] for row in stages["link compiler"]["linker_inputs"]}
        self.assertEqual(link_inputs[str(third_work / "compiler.o")], digest(third_work / "compiler.o"))
        self.assertEqual(link_inputs[str(third_work / "system.o")], digest(self.support))
        self.assertGreater(len(link_inputs), 2)

        root = self.folder / "independent.c"
        root.write_bytes(b'#pragma megados role program\n#include "number.h"\n#include "number.h"\n'
                         b'static long twice(long value) { return value + value; }\n'
                         b'long stream_main(void) { return twice(NUMBER) + 1; }\n')
        header = self.folder / "guarded.h"
        header.write_bytes(b"#ifndef NUMBER_H\n#define NUMBER_H 1\n"
                           b"enum witness { NUMBER = 18 };\n#endif\n")
        witness = self.folder / "independent"
        compiled = self.run_driver("selfhost.py", "compile", "--compiler", third,
                                   "--header", "number.h", header, "-o", witness, root)
        program_work = Path(os.fsdecode(compiled.stdout.strip()))
        program = json.loads((program_work / "report.json").read_text())
        stage, = (stage for stage in program["stages"] if stage["stage"] == "translate program")
        self.assertEqual(program["input_compiler"]["path"], str(third))
        self.assertEqual(stage["translator"]["sha256"], digest(third))
        result = subprocess.run([witness, "0", "0"], capture_output=True, timeout=10)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (37, b"", b""))

    def diagnostic(self, compiler):
        result = subprocess.run([compiler, "2097152", "262144"], cwd=self.folder,
                                input=b"#pragma megados role program\n\x1eH\n",
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stdout, b"")
        return result.stderr

    def test_included_source_edit_missing_input_and_clean_retry(self):
        source = self.source / "full" / "translate.inc"
        original = source.read_bytes()
        self.assertEqual(original.count(b'"missing entry"'), 1)
        output = self.folder / "clean original" / "CC"
        original_work, _, _ = self.rebuild(self.first, output)
        changed_artifacts = ("compiler.frame", *COMPILER_PRODUCTS)
        initial = {name: (original_work / name).read_bytes() for name in FIXED_POINT_FILES}
        self.assertEqual(self.diagnostic(output), b"byte 29 - missing entry\r\n")
        shutil.rmtree(original_work)
        self.first.unlink()

        source.write_bytes(original.replace(b'"missing entry"', b'"changed entry"'))
        edited = self.folder / "clean edit" / "CC"
        edited_work, edited_report, _ = self.rebuild(output, edited)
        self.assertEqual(self.diagnostic(edited), b"byte 29 - changed entry\r\n")
        for name in changed_artifacts:
            self.assertNotEqual((edited_work / name).read_bytes(), initial[name], name)
        header, = (row for row in edited_report["translation"]["headers"]
                   if row["name"] == "full/translate.inc")
        self.assertEqual(header["sha256"], digest(source))
        shutil.rmtree(edited_work)

        source.unlink()
        previous = output.stat()
        missing, report, result = self.rebuild(edited, output, expected=1)
        self.assertIn(b"missing compiler source:", result.stderr)
        self.assertIn(os.fsencode(source), result.stderr)
        self.assertIn(str(source), report["error"])
        self.assertFalse((missing / "compiler.frame").exists())
        self.assertFalse((missing / "compiler.o").exists())
        self.assertFalse(any(stage["stage"] == "translate compiler" for stage in report["stages"]))
        self.assertEqual(output.stat().st_ino, previous.st_ino)
        self.assertEqual(output.stat().st_mode, previous.st_mode)
        self.assertEqual(output.read_bytes(), initial["image"])
        self.assertEqual(self.diagnostic(output), b"byte 29 - missing entry\r\n")
        shutil.rmtree(missing)

        source.write_bytes(original)
        restored_work, restored, _ = self.rebuild(edited, output)
        self.assertNotEqual(output.stat().st_ino, previous.st_ino)
        self.assertEqual(restored["input_compiler"]["sha256"], digest(edited))
        for name in FIXED_POINT_FILES:
            self.assertEqual((restored_work / name).read_bytes(), initial[name], name)
        self.assertEqual(output.read_bytes(), initial["image"])
        self.assertEqual(self.diagnostic(output), b"byte 29 - missing entry\r\n")

    def test_rejects_linked_inputs_and_tool_aliases(self):
        output = self.folder / "destination"
        source = self.source / "full" / "translate.inc"
        clang = self.folder / "link driver #$"
        clang.write_text("#!/bin/sh\nexit 98\n")
        clang.chmod(0o700)
        for original in (self.first, self.support, source, clang):
            with self.subTest(original=original):
                os.link(original, output)
                previous = output.read_bytes()
                _, report, result = self.rebuild(self.first, output, "--clang", clang, expected=1)
                self.assertIn(b"publication aliases an input", result.stderr)
                self.assertFalse(report["stages"] and report["stages"][-1]["stage"] == "publish")
                self.assertTrue(output.samefile(original))
                self.assertEqual(output.read_bytes(), previous)
                output.unlink()

        replacement = self.source / "replacement.inc"
        source.rename(replacement)
        source.symlink_to(replacement)
        _, report, result = self.rebuild(self.first, output, expected=1)
        self.assertIn(b"invalid compiler source", result.stderr)
        self.assertIn(str(source), report["error"])
        self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
