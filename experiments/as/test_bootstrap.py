"""Build the complete replacement AS through seed CC, AS and LD.

The native executable is a reference. Core #83 supplies the decisive guest
run of the rebuilt PE, uses it to assemble LD and a second program, and then
runs that program through the rebuilt linker.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "ccstream"))
import build_cc as builder

SOURCE = HERE / "bootstrap.c"
HOST = HERE.parent / "ld/bootstrap_host.c"
ORDINARY = HERE / "as.c"
LINKER_SOURCE = HERE.parent / "ld/bootstrap.c"
SECOND = b".text\n.globl program_main\nprogram_main:\n movq $29, %rax\n retq\n"


class BootstrapAssemblerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.work = Path(folder.name)
        compiler = builder.seed.PORT.cpu.compiler()[0]
        flags = [compiler, "-std=c23", "-Wall", "-Wextra", "-Werror", "-O2"]
        include = ["-iquote", builder.seed.CORE / builder.seed.ENTRY.parent]
        sources = {
            "cc": [builder.SOURCE, HERE / "host_streams.c"],
            "as": [ORDINARY, HERE / "host_streams.c"],
            "ld": [HERE.parent / "ld/ld.c", HERE / "host_streams.c"],
            "bootstrap": [SOURCE, HOST],
        }
        for name, units in sources.items():
            subprocess.run([*flags, *include, *units, "-o", cls.work / name], check=True)

    def invoke(self, tool, source, capacity, log=4096, status=0, *extra):
        proc = subprocess.run([self.work / tool, str(capacity), str(log), *map(str, extra)],
                              input=source, capture_output=True, timeout=30)
        self.assertEqual(proc.returncode, status, proc.stderr)
        return proc.stdout, proc.stderr

    def translate(self, source):
        assembly, cc_log = self.invoke("cc", source, 256*1024)
        self.assertEqual(cc_log,
                         f"arena={len(source)+len(assembly)} stack_sample=0\r\n".encode())
        return assembly

    def build_replacement(self):
        source = SOURCE.read_bytes()
        assembly = self.translate(source)
        obj, as_log = self.invoke("as", assembly, 128*1024)
        self.assertEqual(as_log, b"assembled\r\n")
        image, ld_log = self.invoke("ld", obj, 64*1024)
        self.assertEqual(ld_log, b"linked\r\n")
        builder.seed.check_program(image, builder.seed.PORT.cpu, SOURCE)
        return assembly, obj, image

    def test_source_boundary_and_first_ordinary_diagnostic(self):
        assembly, diagnostic = self.invoke("cc", ORDINARY.read_bytes(), 256*1024, status=1)
        self.assertEqual(assembly, b"")
        self.assertEqual(
            diagnostic,
            b"error at line 3, byte 142 - expected long or unsigned function\r\n"
            b"arena=24499 stack_sample=0\r\n",
        )

    def test_seed_chain_builds_a_bounded_replacement(self):
        assembly, obj, image = self.build_replacement()
        self.assertLessEqual(len(SOURCE.read_bytes()), 32*1024)
        self.assertLessEqual(len(assembly), 256*1024)
        self.assertLessEqual(len(obj), 128*1024)
        self.assertLessEqual(len(image), 64*1024)
        self.assertIn(b"write_log_byte:", assembly)
        self.assertIn(b"MD0-SYSV-LP64-NR", obj)

    def test_native_reference_matches_real_compiler_output(self):
        assembler_assembly, replacement_object, _ = self.build_replacement()
        linker_assembly = self.translate(LINKER_SOURCE.read_bytes())
        self.assertNotEqual(replacement_object, self.invoke("as", SECOND, 16*1024)[0])

        for name, assembly in (("replacement", assembler_assembly),
                               ("linker", linker_assembly),
                               ("second", SECOND)):
            with self.subTest(name=name):
                expected = self.invoke("as", assembly, 128*1024)
                actual = self.invoke("bootstrap", assembly, 128*1024)
                self.assertEqual(actual, expected)

    def test_failures_leave_prefixes_and_fresh_retry_succeeds(self):
        expected, _ = self.invoke("bootstrap", SECOND, 16*1024)
        for capacity in (0, len(expected)-1):
            with self.subTest(capacity=capacity):
                ordinary = self.invoke("as", SECOND, capacity, status=1)
                replacement = self.invoke("bootstrap", SECOND, capacity, status=1)
                self.assertEqual(replacement, ordinary)
                self.assertEqual(replacement[0], expected[:capacity])
        self.assertEqual(self.invoke("bootstrap", SECOND, len(expected)),
                         (expected, b"assembled\r\n"))

        output, log = self.invoke("bootstrap", SECOND, 16*1024, log=4, status=2)
        self.assertEqual(output, expected)
        self.assertEqual(log, b"asse")
        output, log = self.invoke("bootstrap", SECOND, 16*1024, 4096, 1, 1)
        self.assertEqual(output, b"")
        self.assertEqual(log, b"line 1, column 2: read failed\r\n")
        output, log = self.invoke("bootstrap", b"x" * (256*1024+1),
                                  16*1024, status=1)
        self.assertEqual(output, b"")
        self.assertEqual(log, b"line 1, column 262145: input limit\r\n")

        malformed = SECOND.replace(b"retq", b"nope")
        self.assertEqual(self.invoke("bootstrap", malformed, 16*1024, status=1),
                         self.invoke("as", malformed, 16*1024, status=1))


if __name__ == "__main__":
    unittest.main(verbosity=2)
