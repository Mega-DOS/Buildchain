"""Public host-stream check for the ordinary compiler entry.

See compiler/README.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from pathlib import Path
from shutil import copy2, copytree
from tempfile import TemporaryDirectory
import os
import subprocess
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
                               check=True)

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


if __name__ == "__main__":
    unittest.main()
