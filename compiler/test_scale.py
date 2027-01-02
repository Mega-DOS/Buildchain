"""Qualify a compiler-sized production-CC program on AMD64 Linux.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import scale
import source_parts


HERE = Path(__file__).resolve().parent


class ScaleChecks(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.work = Path(workspace.name)
        self.exe = self.work / "program"

    def sources(self, name="sources", change=0):
        return scale.write_sources(self.work / name, change)

    def build(self, sources, assembly_limit=32768):
        return subprocess.run(
            [sys.executable, "-B", HERE / "linux.py", "-o", self.exe,
             "--assembly-limit", str(assembly_limit), *sources],
            capture_output=True, timeout=180)

    def run_program(self):
        with tempfile.TemporaryFile() as result:
            fd = result.fileno()
            run = subprocess.run([self.exe, str(fd)], pass_fds=(fd,), timeout=10)
            result.seek(0)
            return run.returncode, result.read()

    @staticmethod
    def evidence(result):
        return Path(result.stdout.decode().strip())

    def test_large_live_graph_exact_workspace_refusal_and_retry(self):
        sources = self.sources()
        self.assertGreaterEqual(sum(path.stat().st_size for path in sources), source_parts.SIZE)
        self.assertEqual(scale.function_count(), 209)
        self.assertGreaterEqual(scale.function_count(), scale.COMPILER_FUNCTIONS)

        built = self.build(sources)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.run_program(), (0, f"{scale.answer():016x}\n".encode()))
        evidence = self.evidence(built)
        report = json.loads((evidence / "report.json").read_text())
        requirements = [row["requirements"] for row in report["translations"]]
        self.assertEqual(sum(row["functions"] for row in requirements), scale.function_count())
        self.assertEqual(sum(row["source_bytes"] for row in requirements),
                         sum(path.stat().st_size for path in sources))
        self.assertGreaterEqual(sum(row["assembly_bytes"] for row in requirements),
                                scale.COMPILER_ASSEMBLY)
        self.assertTrue(all(row["workspace_bytes"] ==
                            row["source_bytes"] + row["assembly_bytes"]
                            for row in requirements))
        self.assertEqual(scale.static_stack_bytes(
            [(evidence / f"{i}.s").read_bytes() for i in range(len(sources))]), 384)
        for name in ("clang", "as", "ld", "objcopy"):
            self.assertGreater(report["tools"][name]["bytes"], 0)
        objects = [report["artifacts"][f"{i}.o"]["bytes"] for i in range(len(sources))]
        self.assertEqual(len(objects), len(sources))
        self.assertTrue(all(size > 0 for size in objects))

        original = self.exe.read_bytes()
        changed = self.sources("changed", 1)
        rebuilt = self.build(changed)
        self.assertEqual(rebuilt.returncode, 0, rebuilt.stderr.decode())
        self.assertEqual(self.run_program(), (0, f"{scale.answer(1):016x}\n".encode()))
        self.assertNotEqual(self.exe.read_bytes(), original)

        # The final large unit has the same assembly after leading trivia.
        row = requirements[scale.UNITS - 1]
        fit_sources = self.sources("fit")
        exact = scale.exact_fit(fit_sources[-2].read_bytes(), row["assembly_bytes"])
        fit_sources[-2].write_bytes(exact)
        fitted = self.build(fit_sources)
        self.assertEqual(fitted.returncode, 0, fitted.stderr.decode())
        self.assertEqual(self.run_program(), (0, f"{scale.answer():016x}\n".encode()))
        fitted_image = self.exe.read_bytes()
        fit_evidence = self.evidence(fitted)
        fit_report = json.loads((fit_evidence / "report.json").read_text())
        exact_row = fit_report["translations"][scale.UNITS - 1]["requirements"]
        self.assertEqual(exact_row["workspace_bytes"], scale.SPACE)

        fit_sources[-2].write_bytes(exact + b" ")
        refused = self.build(fit_sources)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn(f"byte {len(exact) + 1} - workspace full\r\n".encode(), refused.stderr)
        self.assertEqual(self.exe.read_bytes(), fitted_image)
        self.assertEqual(self.run_program(), (0, f"{scale.answer():016x}\n".encode()))
        refused_evidence = self.evidence(refused)
        self.assertEqual((refused_evidence / f"{scale.UNITS - 1}.s").read_bytes(), b"")

        fit_sources[-2].write_bytes(exact)
        retried = self.build(fit_sources)
        self.assertEqual(retried.returncode, 0, retried.stderr.decode())
        self.assertEqual(self.exe.read_bytes(), fitted_image)
        self.assertEqual(self.run_program(), (0, f"{scale.answer():016x}\n".encode()))


if __name__ == "__main__":
    unittest.main()
