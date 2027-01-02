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

import full_parts
import source_parts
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

            def build(options=()):
                subprocess.run([compiler, host.NO_DEFAULT_CONFIG, "-std=c23", "-Wall", "-Wextra",
                                "-Werror", "-O2", *options, str(compiler_root / "cc.c"),
                                str(temp_root / host_runtime),
                                "-o", str(host_binary)], check=True)

            def invoke():
                return subprocess.run([host_binary, "32768", "4096"],
                                      input=b"#pragma megados role program\nlong program_main(void) { return 29; }\n",
                                      capture_output=True, check=True).stdout

            hosted = ("-DCC_HOSTED", "-DCC_HOST_SPACE=1048576",
                      "-DCC_HOST_OUTPUT=524288", "-DCC_HOST_LOG=65536",
                      "-DCC_HOST_FUNCTIONS=32", "-DCC_HOST_NODES=1024",
                      "-DCC_HOST_DEPTH=24", "-DCC_HOST_OBJECTS=32", "-DCC_HOST_STORAGE=786432")
            for profile, options in (("parts", ()), ("full", hosted)):
                with self.subTest(profile=profile):
                    build(options)
                    original = invoke()
                    part = compiler_root / profile / "translate.inc"
                    saved = part.read_bytes()
                    part.write_bytes(saved.replace(b".role program\\n",
                                                   b".role changed\\n", 1))
                    build(options)
                    changed = invoke()
                    self.assertNotEqual(changed, original)
                    self.assertIn(b".role changed", changed)
                    part.write_bytes(saved)

    def test_base_and_full_manifests_and_future_guest_seam(self):
        self.assertEqual(len(source_parts.source()), source_parts.SIZE)
        self.assertEqual(len(full_parts.source()), full_parts.SIZE)
        refused = subprocess.run([
            os.environ.get("CLANG", "clang"), "-std=c23", "-DCC_FULL_GUEST",
            "-fsyntax-only", HERE / "cc.c"], capture_output=True)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn(b"full guest capacity adapter is not implemented", refused.stderr)

    def test_base_and_full_profiles_match_on_the_shared_language_corpus(self):
        compiler = os.environ.get("CLANG", "clang")
        corpus = (
            (HERE / "witness.c").read_bytes(),
            b"static void stop(bool yes){if(yes)return;}"
            b"long program_main(void){stop(false);return 7;}",
            b"long program_main(void){return (2+3)*4<21&&8u>>2==2;}",
            b"struct A{long x;};static struct A a;"
            b"long program_main(void){return !&a;}",
        )
        with TemporaryDirectory() as temp:
            root = Path(temp)
            binary = root / "CC"
            runtime = ROOT / "experiments/ld/bootstrap_host.c"

            def build(options):
                subprocess.run([compiler, "-std=c23", "-Wall", "-Wextra", "-Werror", "-O2",
                                *options, HERE / "cc.c", runtime, "-o", binary], check=True)

            def translate(source):
                result = subprocess.run([binary, "32768", "4096"], input=source,
                                        capture_output=True, timeout=10, check=True)
                return result.stdout, result.stderr

            build(())
            base = [translate(source) for source in corpus]
            build(("-DCC_HOSTED", "-DCC_HOST_SPACE=1048576",
                   "-DCC_HOST_OUTPUT=524288", "-DCC_HOST_LOG=65536",
                   "-DCC_HOST_FUNCTIONS=32", "-DCC_HOST_NODES=1024",
                   "-DCC_HOST_DEPTH=24", "-DCC_HOST_OBJECTS=32", "-DCC_HOST_STORAGE=786432"))
            self.assertEqual([translate(source) for source in corpus], base)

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
            part = compiler_root / "full" / "tokens.inc"
            missing = part.with_suffix(".missing")
            fallback = temp_root / "outside" / "full"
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
