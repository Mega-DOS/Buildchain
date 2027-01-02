"""Public host-stream check for the ordinary compiler entry.

See compiler/README.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from pathlib import Path
from shutil import copytree
from shutil import which
from tempfile import TemporaryDirectory
import subprocess
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


class SourceEntry(unittest.TestCase):
    def test_host_build_uses_entry_and_observes_included_part_edits(self):
        compiler = which("clang")
        self.assertIsNotNone(compiler)
        with TemporaryDirectory() as temp:
            root = Path(temp) / "compiler"
            copytree(HERE, root, ignore=lambda _directory, names: {
                name for name in names if name in {"__pycache__", ".build"}
            })
            binary = Path(temp) / "cc"
            runtime = Path(temp) / "stream.c"
            runtime.write_text("""#include <stdio.h>
#include <stdlib.h>
long stream_main(void);
static unsigned room, log_room;
long have_input(void) { return 1; }
long have_output(void) { return 1; }
long have_log(void) { return 1; }
long read_byte(void) { int c = getchar(); return c == EOF ? -1 : c; }
long write_byte(long c) { if (!room) return 1; --room; return putchar((int)c) == EOF; }
long write_log_byte(long c) { if (!log_room) return 1; --log_room; return fputc((int)c, stderr) == EOF; }
int main(int argc, char **argv) {
  if (argc != 3) return 2;
  room = strtoul(argv[1], 0, 10); log_room = strtoul(argv[2], 0, 10);
  return stream_main();
}
""")

            def build():
                subprocess.run([compiler, "-std=c23", "-Wall", "-Wextra", "-Werror", "-O2",
                                str(root / "cc.c"), str(runtime), "-o", str(binary)], check=True)

            def invoke():
                return subprocess.run([binary, "32768", "4096"],
                                      input=b"#pragma megados role program\nlong program_main(void) { return 29; }\n",
                                      capture_output=True, check=True).stdout

            build()
            original = invoke()
            part = root / "parts" / "translate.inc"
            part.write_bytes(part.read_bytes().replace(b".role program\\n", b".role changed\\n", 1))
            build()
            changed = invoke()
            self.assertNotEqual(changed, original)
            self.assertIn(b".role changed", changed)


if __name__ == "__main__":
    unittest.main()
