"""Build the complete replacement LD through seed CC, AS and LD.

The native executable is a reference. Core #81 supplies the decisive guest
run of the rebuilt PE and a separately assembled second program.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from itertools import permutations
from pathlib import Path
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "ccstream"))
import build_cc as builder
from bootstrap_test import BootstrapTools, DESTINATIONS, check_arena

sys.path.insert(0, str(HERE.parent / "ld-trial"))
import link_object_case
from direct import CALLER, HELPER, THIRD, counted, expected, failures
from direct import FOUR, FILL, LIMIT, four_image, four_failures, padded_caller

SOURCE = HERE / "bootstrap.c"
ASSEMBLY_LIMIT, OBJECT_LIMIT, IMAGE_LIMIT = DESTINATIONS["ld"]
ORDINARY = HERE / "ld.c"
SECOND = b".text\n.globl program_main\nprogram_main:\n movq $29, %rax\n retq\n"


class BootstrapLinkerTests(BootstrapTools):
    source = SOURCE

    def build_replacement(self):
        source = SOURCE.read_bytes()
        assembly, cc_log = self.invoke("cc", source, ASSEMBLY_LIMIT)
        check_arena(source, assembly, cc_log, "seed")
        obj, as_log = self.invoke("as", assembly, OBJECT_LIMIT)
        self.assertEqual(as_log, b"assembled\r\n")
        image, ld_log = self.invoke("ld", obj, IMAGE_LIMIT)
        self.assertEqual(ld_log, b"linked\r\n")
        builder.seed.check_program(image, builder.seed.PORT.cpu, SOURCE)
        return assembly, obj, image

    def test_source_boundary_and_first_ordinary_diagnostic(self):
        ordinary = ORDINARY.read_bytes()
        bootstrap = SOURCE.read_bytes()
        start = ordinary.index(b"enum kind")
        ordinary_core = ordinary[start:ordinary.index(b"\nstatic bool send", start)]
        start = bootstrap.index(b"enum kind")
        bootstrap_core = bootstrap[start:bootstrap.index(b"\nlong have_input", start)]
        self.assertEqual(bootstrap_core, ordinary_core)

        assembly, diagnostic = self.invoke("cc", ordinary, 128*1024, status=1)
        self.assertEqual(assembly, b"")
        self.assertEqual(
            diagnostic,
            f"error at line 4, byte {ordinary.index(b'#include')} - expected long or unsigned function\r\n".encode()
            + f"arena={len(ordinary)+6} stack_sample=0\r\n".encode(),
        )

    def test_counted_objects_and_refusals_match_in_both_shells(self):
        caller, helper, third = [self.invoke("as", unit, 4096)[0] for unit in (CALLER, HELPER, THIRD)]
        for label, bad, why in failures(caller, helper, third):
            with self.subTest(case=label):
                result = self.invoke("ld", bad, 4096, status=1)
                self.assertEqual(result[0], b"")
                self.assertIn(why, result[1])
                self.assertEqual(self.invoke("bootstrap", bad, 4096, status=1), result)
        for objects in ((helper, caller), (helper, third, caller)):
            image = expected(len(objects) == 3)
            self.assertEqual(self.invoke("bootstrap", counted(*objects), len(image)),
                             (image, b"linked\r\n"))

    def test_four_members_in_both_shells(self):
        objects = [self.invoke("as", source, LIMIT)[0] for source in FOUR]
        full, over = [counted(self.invoke("as", padded_caller(n), LIMIT)[0], *objects[1:])
                      for n in (0, 1)]
        self.assertEqual((len(full), len(over)), (LIMIT, LIMIT+1))
        image = four_image()
        large = four_image(FILL)
        for tool in ("ld", "bootstrap"):
            for order in permutations(objects):
                self.assertEqual(self.invoke(tool, counted(*order), len(image)), (image, b"linked\r\n"))
            self.assertEqual(self.invoke(tool, full, len(large)), (large, b"linked\r\n"))
            for label, bad, why in (*four_failures(*objects), ("over", over, b"object limit")):
                with self.subTest(tool=tool, case=label):
                    self.assertEqual(self.invoke(tool, bad, len(large), status=1), (b"", why + b"\r\n"))
            self.assertEqual(self.invoke(tool, full, len(large)-1, status=1),
                             (large[:-1], b"output full\r\n"))
            self.assertEqual(self.invoke(tool, counted(*objects), len(image)), (image, b"linked\r\n"))

    def test_seed_chain_builds_a_bounded_replacement(self):
        assembly, obj, image = self.build_replacement()
        self.assertLessEqual(len(assembly), ASSEMBLY_LIMIT)
        self.assertLessEqual(len(obj), OBJECT_LIMIT)
        self.assertLessEqual(len(image), IMAGE_LIMIT)
        self.assertIn(b"write_log_byte:", assembly)
        self.assertIn(b"MD0-SYSV-LP64-NR", obj)

    def test_native_reference_links_itself_and_a_second_program(self):
        assembly, replacement_object, _ = self.build_replacement()
        second_object, log = self.invoke("as", SECOND, 16*1024)
        self.assertEqual(log, b"assembled\r\n")
        self.assertNotEqual(replacement_object, second_object)
        self.assertIn(b" call link_object", assembly)

        for name, obj in (("replacement", replacement_object),
                          ("relocations", link_object_case.OBJECT),
                          ("second", second_object)):
            with self.subTest(name=name):
                expected, expected_log = self.invoke("ld", obj, 32*1024)
                actual, actual_log = self.invoke("bootstrap", obj, 32*1024)
                self.assertEqual((actual, actual_log), (expected, expected_log))
                if name == "relocations":
                    self.assertEqual(actual, link_object_case.EXPECTED)

    def test_staged_image_detects_each_damaged_byte(self):
        # Link once, then repeat the caller's original checks on the same
        # image with one changed byte at a time. Include every padding byte.
        link = b"const char *why = link_object();"
        self.assertEqual(link_object_case.SOURCE.count(link), 1)
        source = link_object_case.SOURCE.replace(
            link, b"const char *why = output ? nullptr : link_object();")
        main = b"""
int main(void) {
    if (program_main() || output != 2560) return 1;
    for (unsigned i = 0; i < output; ++i) {
        image[i] ^= 1;
        if (program_main() != 3) return 2;
        image[i] ^= 1;
    }
    return 0;
}
"""
        probe = self.work / "check-image"
        subprocess.run([builder.seed.PORT.cpu.compiler()[0], "-std=c23", "-O2",
                        "-x", "c", "-", "-o", probe], input=source + main, check=True)
        subprocess.run([probe], check=True)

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
