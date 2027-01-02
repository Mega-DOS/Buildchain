"""Public host-stream check for the ordinary compiler entry.

See compiler/README.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from pathlib import Path
from shutil import copy2, copytree
from tempfile import TemporaryDirectory
import os
import subprocess
import sys
import unittest

import host

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


class SourceEntry(unittest.TestCase):
    def test_host_build_uses_entry_and_observes_included_part_edits(self):
        compiler = os.environ.get("CLANG", "clang")
        with TemporaryDirectory() as temp:
            temp_root = Path(temp)
            compiler_root = temp_root / "compiler"
            copytree(HERE, compiler_root, ignore=lambda _directory, names: {
                name for name in names if name in {"__pycache__", ".build"}
            })
            host_binary = temp_root / "cc"
            host_runtime = Path("experiments/ld/bootstrap_host.c")
            (temp_root / host_runtime.parent).mkdir(parents=True)
            copy2(ROOT / host_runtime, temp_root / host_runtime)

            def build():
                subprocess.run(host.command(compiler, host_binary, compiler_root / host.ENTRY.name),
                               check=True, env=host.clang_environment())

            def invoke():
                return subprocess.run([host_binary, "32768", "4096"],
                                      input=b"#pragma megados role program\nlong program_main(void) { return 29; }\n",
                                      capture_output=True, check=True).stdout

            build()
            original = invoke()
            part = compiler_root / "parts" / "translate.inc"
            part.write_bytes(part.read_bytes().replace(b".role program\\n", b".role changed\\n", 1))
            build()
            changed = invoke()
            self.assertNotEqual(changed, original)
            self.assertIn(b".role changed", changed)

    def test_host_build_cannot_take_a_missing_part_from_the_environment(self):
        compiler = os.environ.get("CLANG", "clang")
        with TemporaryDirectory() as temp:
            temp_root = Path(temp)
            compiler_root = copytree(HERE, temp_root / "compiler", ignore=lambda _directory, names: {
                name for name in names if name in {"__pycache__", ".build"}
            })
            host_runtime = Path("experiments/ld/bootstrap_host.c")
            (temp_root / host_runtime.parent).mkdir(parents=True)
            copy2(ROOT / host_runtime, temp_root / host_runtime)
            part = compiler_root / "parts" / "tokens.inc"
            missing = part.with_suffix(".missing")
            fallback = temp_root / "outside" / "parts"
            fallback.mkdir(parents=True)
            (fallback / part.name).write_bytes(part.read_bytes())
            part.rename(missing)

            hostile = {
                "CPATH": str(fallback.parent),
                "C_INCLUDE_PATH": str(fallback.parent),
                "CCC_OVERRIDE_OPTIONS": f"+-I{fallback.parent}",
            }
            for variable, value in hostile.items():
                with self.subTest(variable=variable):
                    host_binary = temp_root / f"cc-{variable.lower()}"
                    environment = os.environ.copy()
                    environment[variable] = value
                    refused = subprocess.run(
                        [sys.executable, "-B", compiler_root / "host.py", "--clang", compiler,
                         "-o", host_binary], capture_output=True, env=environment, timeout=10)
                    self.assertNotEqual(refused.returncode, 0)
                    self.assertFalse(host_binary.exists())

            missing.rename(part)
            retried = subprocess.run(
                [sys.executable, "-B", compiler_root / "host.py", "--clang", compiler,
                 "-o", temp_root / "cc"], capture_output=True, timeout=10)
            self.assertEqual(retried.returncode, 0, retried.stderr.decode())


if __name__ == "__main__":
    unittest.main()
