"""Build the complete replacement LD through seed CC, AS and LD.

The native executable is a reference. Core #81 supplies the decisive guest
run of the rebuilt PE and a separately assembled second program.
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

sys.path.insert(0, str(HERE.parent / "ld-trial"))
from link_object_case import OBJECT as RELOCATION_OBJECT

SOURCE = HERE / "bootstrap.c"
HOST = HERE / "bootstrap_host.c"
ORDINARY = HERE / "ld.c"
SECOND = b".text\n.globl program_main\nprogram_main:\n movq $29, %rax\n retq\n"


class BootstrapLinkerTests(unittest.TestCase):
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
            "ld": [ORDINARY, HERE.parent / "as/host_streams.c"],
            "bootstrap": [SOURCE, HOST],
        }
        for name, units in sources.items():
            subprocess.run([*flags, *include, *units, "-o", cls.work / name], check=True)

    def invoke(self, tool, source, capacity, log=4096, status=0, *extra):
        proc = subprocess.run([self.work / tool, str(capacity), str(log), *map(str, extra)],
                              input=source, capture_output=True, timeout=20)
        self.assertEqual(proc.returncode, status, proc.stderr)
        return proc.stdout, proc.stderr

    def build_replacement(self):
        source = SOURCE.read_bytes()
        assembly, cc_log = self.invoke("cc", source, 128*1024)
        self.assertEqual(cc_log,
                         f"arena={len(source)+len(assembly)} stack_sample=0\r\n".encode())
        obj, as_log = self.invoke("as", assembly, 32*1024)
        self.assertEqual(as_log, b"assembled\r\n")
        image, ld_log = self.invoke("ld", obj, 32*1024)
        self.assertEqual(ld_log, b"linked\r\n")
        builder.seed.check_program(image, builder.seed.PORT.cpu, SOURCE)
        return assembly, obj, image

    def test_source_boundary_and_first_ordinary_diagnostic(self):
        ordinary = ORDINARY.read_bytes()
        bootstrap = SOURCE.read_bytes()
        start = ordinary.index(b"static unsigned align(")
        ordinary_core = ordinary[start:ordinary.index(b"\nstatic bool send", start)]
        start = bootstrap.index(b"static unsigned align(")
        bootstrap_core = bootstrap[start:bootstrap.index(b"\nlong have_input", start)]
        self.assertEqual(bootstrap_core, ordinary_core)

        assembly, diagnostic = self.invoke("cc", ordinary, 128*1024, status=1)
        self.assertEqual(assembly, b"")
        self.assertEqual(
            diagnostic,
            b"error at line 4, byte 199 - expected long or unsigned function\r\n"
            b"arena=14742 stack_sample=0\r\n",
        )

    def test_seed_chain_builds_a_bounded_replacement(self):
        assembly, obj, image = self.build_replacement()
        self.assertLessEqual(len(SOURCE.read_bytes()), 16*1024)
        self.assertLessEqual(len(assembly), 128*1024)
        self.assertLessEqual(len(obj), 32*1024)
        self.assertLessEqual(len(image), 32*1024)
        self.assertIn(b"write_log_byte:", assembly)
        self.assertIn(b"MD0-SYSV-LP64-NR", obj)

    def test_native_reference_links_itself_and_a_second_program(self):
        assembly, replacement_object, _ = self.build_replacement()
        second_object, log = self.invoke("as", SECOND, 16*1024)
        self.assertEqual(log, b"assembled\r\n")
        self.assertNotEqual(replacement_object, second_object)
        self.assertIn(b" call link_object", assembly)

        for name, obj in (("replacement", replacement_object),
                          ("relocations", RELOCATION_OBJECT),
                          ("second", second_object)):
            with self.subTest(name=name):
                expected, expected_log = self.invoke("ld", obj, 32*1024)
                actual, actual_log = self.invoke("bootstrap", obj, 32*1024)
                self.assertEqual((actual, actual_log), (expected, expected_log))

    def test_failures_leave_prefixes_and_fresh_retry_succeeds(self):
        second_object, _ = self.invoke("as", SECOND, 16*1024)
        expected, _ = self.invoke("bootstrap", second_object, 32*1024)
        for capacity in (0, 511, len(expected)-1):
            with self.subTest(capacity=capacity):
                prefix, log = self.invoke("bootstrap", second_object, capacity, status=1)
                self.assertEqual(prefix, expected[:capacity])
                self.assertEqual(log, b"output full\r\n")
        self.assertEqual(self.invoke("bootstrap", second_object, len(expected)),
                         (expected, b"linked\r\n"))

        output, log = self.invoke("bootstrap", second_object, 32*1024, log=4, status=2)
        self.assertEqual(output, expected)
        self.assertEqual(log, b"link")
        output, log = self.invoke("bootstrap", second_object, 32*1024, 4096, 1, 1)
        self.assertEqual(output, b"")
        self.assertEqual(log, b"read failed\r\n")
        output, log = self.invoke("bootstrap", bytes(128*1024+1), 32*1024, status=1)
        self.assertEqual(output, b"")
        self.assertEqual(log, b"object limit\r\n")


if __name__ == "__main__":
    unittest.main(verbosity=2)
