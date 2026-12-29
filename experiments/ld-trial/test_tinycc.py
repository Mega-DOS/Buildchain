"""experiments/ld-trial/test_tinycc.py | Test the external compiler adapter.

Host checks for the bounded LD trial. See README.md for the Q35 companion.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
from pathlib import Path
import os
import subprocess
from tempfile import TemporaryDirectory
import unittest

from build_tinycc import build, HERE


class TinyCCTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = TemporaryDirectory()
        cls.addClassCleanup(work.cleanup)
        cls.compiler = Path(work.name) / "md-tcc"
        build(Path(os.environ["TINYCC"]), cls.compiler)

    def test_symbolic_call(self):
        lines = (HERE.parent / "ld/ld.c").read_bytes().splitlines(keepends=True)
        align, = (line for line in lines if line.startswith(b"static unsigned align("))
        source = align + b"long program_main(void) { return align(513, 512); }\n"
        asm = subprocess.check_output([self.compiler], input=source)
        self.assertTrue(asm.startswith(b".text\nalign:\n"))
        self.assertNotIn(b".globl align", asm)
        self.assertIn(b" call align\n", asm)
        self.assertIn(b" andq ", asm)
        self.assertIn(b" notq ", asm)
        self.assertIn(b" movl %eax, %eax", asm)

    def test_no_partial_output(self):
        for source in (b"long program_main(void) { return 1; } garbage",
                       b"int unused; long program_main(void) { return 1; }",
                       b"long program_main(void) { return 1; }\0",
                       b"long program_main(void) { return 1; }" + b" " * 131072,
                       b"long f(long x) {return x * x;} long program_main(void){return f(2);}",
                       b"long f(long x) {return x;}",
                       b"long f(long x) {if (x) return 1; return 2;} long program_main(void){return f(0);}"):
            with self.subTest(prefix=source[:32]):
                p = subprocess.run([self.compiler], input=source, capture_output=True)
                self.assertIn(p.returncode, (1, 2), p.stderr)
                self.assertEqual(p.stdout, b"")


if __name__ == "__main__":
    unittest.main()
