"""Qualify a compiler-sized production-CC program on AMD64 Linux.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from shutil import copy2

import scale
import source_parts


HERE = Path(__file__).resolve().parent


class ScaleChecks(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.work = Path(workspace.name)
        self.exe = self.work / "program"

    def source(self, name, contents):
        path = self.work / name
        path.write_bytes(contents)
        return path

    def build(self, source, workspace_limit=scale.HOST_SPACE):
        return subprocess.run(
            [sys.executable, "-B", HERE / "linux.py", "-o", self.exe,
             "--workspace-limit", str(workspace_limit),
             "--assembly-limit", str(scale.HOST_OUTPUT),
             "--diagnostic-limit", str(scale.HOST_LOG),
             "--function-limit", "256", "--node-limit", "128", source],
            capture_output=True, timeout=180)

    def run_program(self, path=None):
        with tempfile.TemporaryFile() as result:
            fd = result.fileno()
            run = subprocess.run([path or self.exe, str(fd)], pass_fds=(fd,), timeout=10)
            result.seek(0)
            return run.returncode, result.read()

    def scale(self, directory, output):
        return subprocess.run([sys.executable, "-B", HERE / "scale.py", "--output", output,
                               directory], capture_output=True, timeout=180)

    @staticmethod
    def evidence(result):
        return Path(result.stdout.decode().strip())

    def test_large_live_graph_exact_workspace_refusal_and_retry(self):
        contents = scale.translation()
        source = self.source("scale.c", contents)
        self.assertGreaterEqual(len(contents), len(source_parts.source()))
        self.assertEqual(scale.function_count(), 209)
        self.assertGreaterEqual(scale.function_count(), scale.COMPILER_FUNCTIONS)

        built = self.build(source)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.run_program(), (0, f"{scale.answer():016x}\n".encode()))
        evidence = self.evidence(built)
        report = json.loads((evidence / "report.json").read_text())
        self.assertEqual(report["compiler_limits"], {
            "workspace_bytes": scale.HOST_SPACE,
            "assembly_bytes": scale.HOST_OUTPUT,
            "diagnostic_bytes": scale.HOST_LOG,
            "signature_rows": 256,
            "usable_signatures": 255,
            "node_rows_per_function": 128,
            "usable_nodes_per_function": 127,
            "nesting": 24,
            "object_rows": 32,
            "static_storage_bytes": 786432,
            "stored_source_offset_bits": 64,
        })
        support = {Path(path).name for path in report["support_sources"]}
        self.assertTrue({"cc.c", "profile_full.h", "host_limits.h", "host_state.h",
                         "host_put.h", "host_recordstate.h", "host_enum.h",
                         "host_enumstore.h", "enums.inc", "bootstrap_host.c",
                         "linux_runtime.c"} <= support)
        self.assertTrue({"limits.inc", "put.inc", "enumfixed.inc", "enumstore.inc"}
                        .isdisjoint(support))
        self.assertEqual(len(report["translations"]), 1)
        requirements = report["translations"][0]["requirements"]
        self.assertEqual(requirements["functions"], scale.function_count())
        self.assertEqual(requirements["source_bytes"], len(contents))
        self.assertGreaterEqual(requirements["assembly_bytes"], scale.COMPILER_ASSEMBLY)
        self.assertEqual(requirements["workspace_bytes"],
                         requirements["source_bytes"] + requirements["assembly_bytes"])
        self.assertEqual(scale.generated_stack_bytes((evidence / "0.s").read_bytes()), 384)
        for name in ("clang", "as", "ld", "objcopy"):
            self.assertGreater(report["tools"][name]["bytes"], 0)
        self.assertGreater(report["artifacts"]["0.o"]["bytes"], 0)

        original = self.exe.read_bytes()
        changed = self.source("changed.c", scale.translation(change=1))
        rebuilt = self.build(changed)
        self.assertEqual(rebuilt.returncode, 0, rebuilt.stderr.decode())
        self.assertEqual(self.run_program(), (0, f"{scale.answer(1):016x}\n".encode()))
        self.assertNotEqual(self.exe.read_bytes(), original)

        # Configure the hosted backing to the substantive graph's measured charge.
        exact = requirements["workspace_bytes"]
        fitted = self.build(source, exact)
        self.assertEqual(fitted.returncode, 0, fitted.stderr.decode())
        self.assertEqual(self.run_program(), (0, f"{scale.answer():016x}\n".encode()))
        fitted_image = self.exe.read_bytes()
        fit_evidence = self.evidence(fitted)
        fit_report = json.loads((fit_evidence / "report.json").read_text())
        self.assertEqual(fit_report["compiler_limits"]["workspace_bytes"], exact)
        exact_row = fit_report["translations"][0]["requirements"]
        self.assertEqual(exact_row["workspace_bytes"], exact)

        overflow_contents = scale.translation(overflow=True)
        self.assertGreater(len(overflow_contents), len(contents))
        self.assertIn(b"accumulated_directory_bytes + 1;", overflow_contents)
        overflow = self.source("overflow.c", overflow_contents)
        refused = self.build(overflow, exact)
        self.assertNotEqual(refused.returncode, 0)
        line = overflow_contents.count(b"\n") + 1
        self.assertIn(f"{overflow}:{line} - workspace full\r\n".encode(), refused.stderr)
        self.assertEqual(self.exe.read_bytes(), fitted_image)
        self.assertEqual(self.run_program(), (0, f"{scale.answer():016x}\n".encode()))
        refused_evidence = self.evidence(refused)
        self.assertEqual((refused_evidence / "0.s").read_bytes(), b"")

        retried = self.build(source, exact)
        self.assertEqual(retried.returncode, 0, retried.stderr.decode())
        self.assertEqual(self.exe.read_bytes(), fitted_image)
        self.assertEqual(self.run_program(), (0, f"{scale.answer():016x}\n".encode()))

    def test_generation_refuses_output_aliases_before_writing(self):
        built = self.build(HERE / "witness.c")
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        saved = self.exe.read_bytes()
        self.assertEqual(self.run_program(), (0, b"0000000100000001\n"))

        for kind in ("same path", "hardlink", "source symlink", "output symlink"):
            with self.subTest(kind=kind):
                case = self.work / kind
                directory = case / "sources"
                directory.mkdir(parents=True)
                generated = directory / "scale.c"
                output = case / "program"
                retained = output
                if kind == "same path":
                    output = generated
                    retained = generated
                    copy2(self.exe, retained)
                elif kind == "hardlink":
                    copy2(self.exe, output)
                    os.link(output, generated)
                elif kind == "source symlink":
                    copy2(self.exe, output)
                    generated.symlink_to(output)
                else:
                    copy2(self.exe, generated)
                    output.symlink_to(generated)
                    retained = generated

                refused = self.scale(directory, output)
                self.assertNotEqual(refused.returncode, 0)
                self.assertEqual(refused.stdout, b"")
                self.assertIn(b"output aliases generated source", refused.stderr)
                self.assertEqual(retained.read_bytes(), saved)
                self.assertEqual(self.run_program(retained), (0, b"0000000100000001\n"))

        retry = self.work / "retry"
        retry.mkdir()
        sentinel = self.work / "unrelated-source-target"
        sentinel.write_bytes(b"do not follow this target\n")
        generated = retry / "scale.c"
        generated.symlink_to(sentinel)
        retried = self.scale(retry, self.exe)
        self.assertEqual(retried.returncode, 0, retried.stderr.decode())
        self.assertEqual(sentinel.read_bytes(), b"do not follow this target\n")
        self.assertFalse(generated.is_symlink())
        self.assertEqual(generated.read_bytes(), scale.translation())
        self.assertEqual(self.run_program(), (0, f"{scale.answer():016x}\n".encode()))


if __name__ == "__main__":
    unittest.main()
