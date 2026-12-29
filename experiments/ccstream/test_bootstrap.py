"""Build and exercise the complete Stage 0 replacement compiler.

The native executable is a reference. Core #85 supplies the decisive guest
run of the rebuilt PE after the seed compiler, assembler and linker are gone.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build_cc as builder
from model import run

SOURCE = HERE / "bootstrap.c"
HOST = HERE.parent / "ld/bootstrap_host.c"
ASSEMBLER_SOURCE = HERE.parent / "as/bootstrap.c"
LINKER_SOURCE = HERE.parent / "ld/bootstrap.c"
SECOND = b"long program_main(void) { return 29; }\n"
SPACE = 496 * 1024
SEED_HEADROOM = 16 * 1024
REPLACEMENT_HEADROOM = 24 * 1024


class BootstrapCompilerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.work = Path(folder.name)
        compiler = builder.seed.PORT.cpu.compiler()[0]
        flags = [compiler, "-std=c23", "-Wall", "-Wextra", "-Werror", "-O2"]
        include = ["-iquote", builder.seed.CORE / builder.seed.ENTRY.parent]
        sources = {
            "cc": [builder.SOURCE, HERE.parent / "as/host_streams.c"],
            "as": [HERE.parent / "as/as.c", HERE.parent / "as/host_streams.c"],
            "ld": [HERE.parent / "ld/ld.c", HERE.parent / "as/host_streams.c"],
            "bootstrap": [SOURCE, HOST],
        }
        for name, units in sources.items():
            subprocess.run([*flags, *include, *units, "-o", cls.work / name], check=True)

    def invoke(self, tool, source, capacity, log=4096, status=0, *extra):
        proc = subprocess.run([self.work / tool, str(capacity), str(log),
                               *map(str, extra)], input=source, capture_output=True,
                              timeout=30)
        self.assertEqual(proc.returncode, status, proc.stderr)
        return proc.stdout, proc.stderr

    def seed_build(self):
        source = SOURCE.read_bytes()
        assembly, cc_log = self.invoke("cc", source, 448*1024)
        self.assertEqual(cc_log,
                         f"arena={len(source)+len(assembly)} stack_sample=0\r\n".encode())
        obj, as_log = self.invoke("as", assembly, 128*1024)
        self.assertEqual(as_log, b"assembled\r\n")
        image, ld_log = self.invoke("ld", obj, 96*1024)
        self.assertEqual(ld_log, b"linked\r\n")
        builder.seed.check_program(image, builder.seed.PORT.cpu, SOURCE)
        return assembly, obj, image

    def test_first_ordinary_diagnostic_is_preserved(self):
        assembly, diagnostic = self.invoke("cc", builder.SOURCE.read_bytes(),
                                           448*1024, status=1)
        self.assertEqual(assembly, b"")
        self.assertEqual(
            diagnostic,
            b"error at line 4, byte 230 - expected long or unsigned function\r\n"
            b"arena=61182 stack_sample=0\r\n",
        )

    def replacement_build(self, source):
        assembly, cc_log = self.invoke("bootstrap", source, 448*1024)
        self.assertEqual(cc_log,
                         f"arena={len(source)+len(assembly)} stack_sample=0\r\n".encode())
        obj, as_log = self.invoke("as", assembly, 128*1024)
        self.assertEqual(as_log, b"assembled\r\n")
        image, ld_log = self.invoke("ld", obj, 96*1024)
        self.assertEqual(ld_log, b"linked\r\n")
        builder.seed.check_program(image, builder.seed.PORT.cpu, SOURCE)
        return assembly, obj, image

    def test_seed_chain_builds_a_bounded_replacement(self):
        assembly, obj, image = self.seed_build()
        self.assertLessEqual(len(SOURCE.read_bytes()), 64*1024)
        self.assertLessEqual(len(assembly), 448*1024)
        self.assertLessEqual(len(obj), 128*1024)
        self.assertLessEqual(len(image), 96*1024)
        self.assertIn(b"write_log_byte:", assembly)
        self.assertIn(b"MD0-SYSV-LP64-NR", obj)
        self.assertGreaterEqual(SPACE - len(SOURCE.read_bytes()) - len(assembly),
                                SEED_HEADROOM)

    def test_native_replacement_rebuilds_itself_as_and_ld(self):
        self.seed_build()
        for name, source in (("cc", SOURCE.read_bytes()),
                             ("as", ASSEMBLER_SOURCE.read_bytes()),
                             ("ld", LINKER_SOURCE.read_bytes())):
            with self.subTest(name=name):
                assembly, obj, image = self.replacement_build(source)
                self.assertTrue(assembly)
                self.assertTrue(obj)
                self.assertTrue(image)
                if name == "cc":
                    self.assertGreaterEqual(SPACE - len(source) - len(assembly),
                                            REPLACEMENT_HEADROOM)

    def test_second_program_is_independent_and_bounded(self):
        assembly, obj, image = self.replacement_build(SECOND)
        self.assertLessEqual(len(assembly), 1024)
        self.assertLessEqual(len(obj), 4096)
        self.assertLessEqual(len(image), 4096)
        self.assertIn(b"movq $29, %rax", assembly)

    def test_byte_promotions_and_wide_logical_operators(self):
        cases = (
            (b"typedef unsigned char uint8_t;long program_main(void){"
             b"uint8_t a=1;uint8_t b=2;return a-b;}", -1),
            (b"typedef unsigned char uint8_t;long program_main(void){"
             b"uint8_t a=255;uint8_t b=1;return a+b;}", 256),
            (b"typedef unsigned char uint8_t;long program_main(void){"
             b"uint8_t a=255;return a+1;}", 256),
            (b"typedef unsigned char uint8_t;long program_main(void){"
             b"uint8_t a=255;return a<<1;}", 510),
            (b"typedef unsigned char uint8_t;long program_main(void){"
             b"uint8_t a=0;return ~a;}", -1),
            (b"typedef unsigned long uint64_t;long program_main(void){"
             b"uint64_t flags=(uint64_t)1<<63;return flags&&1;}", 1),
            (b"typedef unsigned long uint64_t;long program_main(void){"
             b"uint64_t flags=(uint64_t)1<<63;return flags||0;}", 1),
        )
        for source, expected in cases:
            with self.subTest(expected=expected, source=source):
                assembly, _ = self.invoke("bootstrap", source, 4096)
                self.assertEqual(run(assembly)[0], expected)

    def test_failures_leave_prefixes_and_fresh_retry_succeeds(self):
        expected, _ = self.invoke("bootstrap", LINKER_SOURCE.read_bytes(), 448*1024)
        for capacity in (0, 10, len(expected)-1):
            with self.subTest(capacity=capacity):
                prefix, log = self.invoke("bootstrap", LINKER_SOURCE.read_bytes(),
                                          capacity, status=1)
                self.assertEqual(prefix, expected[:capacity])
                self.assertIn(b"output full", log)
        self.assertEqual(self.invoke("bootstrap", LINKER_SOURCE.read_bytes(), len(expected)),
                         (expected,
                          f"arena={len(LINKER_SOURCE.read_bytes())+len(expected)} "
                          "stack_sample=0\r\n".encode()))

        invalid = b"long program_main(void) { return ; }\n"
        output, log = self.invoke("bootstrap", invalid, 4096, status=1)
        self.assertEqual(output, b"")
        self.assertIn(b"expected expression", log)
        output, log = self.invoke("bootstrap", invalid, 4096, log=4, status=2)
        self.assertEqual(output, b"")
        self.assertEqual(log, b"erro")
        output, log = self.invoke("bootstrap", SECOND, 4096, 4096, 1, 0)
        self.assertEqual(output, b"")
        self.assertIn(b"read failed", log)
        output, log = self.invoke("bootstrap", SECOND, 4096, 4096, 2,
                                  4294967295, 2)
        self.assertEqual((output, log), (b"", b""))
        output, log = self.invoke("bootstrap", b"x" * (496*1024+1), 4096, status=1)
        self.assertEqual(output, b"")
        self.assertIn(b"arena exhausted", log)


if __name__ == "__main__":
    unittest.main(verbosity=2)
