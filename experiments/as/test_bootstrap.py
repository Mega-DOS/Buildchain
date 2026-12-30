"""Build the complete replacement AS through seed CC, AS and LD.

The native executable is a reference. Core #83 supplies the decisive guest
run of the rebuilt PE, uses it to assemble LD and a second program, and then
runs that program through the rebuilt linker.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from pathlib import Path
from struct import unpack_from
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "ccstream"))
import build_cc as builder
from bootstrap_test import BootstrapTools, DESTINATIONS, check_arena

SOURCE = HERE / "bootstrap.c"
ASSEMBLY_LIMIT, OBJECT_LIMIT, IMAGE_LIMIT = DESTINATIONS["as"]
ORDINARY = HERE / "as.c"
LINKER_SOURCE = HERE.parent / "ld/bootstrap.c"
SECOND = b".text\n.globl program_main\nprogram_main:\n movq $29, %rax\n retq\n"


class BootstrapAssemblerTests(BootstrapTools):
    source = SOURCE

    def translate(self, source):
        assembly, cc_log = self.invoke("cc", source, ASSEMBLY_LIMIT)
        check_arena(source, assembly, cc_log, "seed")
        return assembly

    def build_replacement(self):
        source = SOURCE.read_bytes()
        assembly = self.translate(source)
        obj, as_log = self.invoke("as", assembly, OBJECT_LIMIT)
        self.assertEqual(as_log, b"assembled\r\n")
        image, ld_log = self.invoke("ld", obj, IMAGE_LIMIT)
        self.assertEqual(ld_log, b"linked\r\n")
        builder.seed.check_program(image, builder.seed.PORT.cpu, SOURCE)
        return assembly, obj, image

    def test_source_boundary_and_first_ordinary_diagnostic(self):
        source = ORDINARY.read_bytes()
        assembly, diagnostic = self.invoke("cc", source, 256*1024, status=1)
        self.assertEqual(assembly, b"")
        # Seed CC reserves the source and opens .text before parsing fails.
        used = len(source) + len(b".text\n")
        self.assertEqual(
            diagnostic,
            b"error at line 3, byte 142 - expected long or unsigned function\r\n"
            + f"arena={used} stack_sample=0\r\n".encode(),
        )

    def test_seed_chain_builds_a_bounded_replacement(self):
        assembly, obj, image = self.build_replacement()
        self.assertLessEqual(len(assembly), ASSEMBLY_LIMIT)
        self.assertLessEqual(len(obj), OBJECT_LIMIT)
        self.assertLessEqual(len(image), IMAGE_LIMIT)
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

    def test_program_request(self):
        request = b"# assemble for ordinary LD\r\n  .role program # no other roles\n"
        legacy = self.invoke("as", SECOND, 512)[0]
        source = request + SECOND
        expected = self.invoke("as", source, 512)
        self.assertEqual(len(expected[0]), len(legacy) + 16)
        self.assertEqual(expected[0][108:140], bytes.fromhex(
            "4d6567612d444f53 0100 2000 0000 6486 01010100 00000000 00000000 00000000"))
        for tool in ("as", "bootstrap"):
            self.assertEqual(self.invoke(tool, source, 512), expected)
            for text, error in (
                    (b".role kernel\n" + SECOND, b"line 1, column 1: expected program role"),
                    (b".role program kernel\n" + SECOND, b"unexpected trailing input"),
                    (request + source, b"role must come first"),
                    (b".stack 4096\n" + source, b"role must come first"),
                    (b".extern unused\n" + source, b"role must come first"),
                    (SECOND + request, b"role must come first"),
                    (request + b".data\n.byte 1", b"program requires .text"),
                    (request + b".text\n.byte 1", b"misplaced directive"),
                    (source + b".section .mdabi", b"unknown section")):
                with self.subTest(tool=tool, text=text):
                    out, log = self.invoke(tool, text, 512, status=1)
                    self.assertEqual(out, b"")
                    self.assertIn(error, log)
            self.assertEqual(self.invoke(tool, source, 512), expected)
            self.assertEqual(self.invoke(tool, SECOND, 512)[0], legacy)

    def test_byte_operands(self):
        for tool in ("as", "bootstrap"):
            for reg in (b"cl", b"dl", b"bl", b"spl", b"bpl", b"sil", b"dil"):
                with self.subTest(tool=tool, reg=reg):
                    unit = b".text\nretq\nsete %" + reg + b"\n"
                    self.assertEqual(self.invoke(tool, unit, 512, status=1),
                                     (b"", b"line 3, column 1: invalid operand\r\n"))
            for instruction, encoding in ((b"sete %al", "0f94c0"),
                                          (b"movzbq (%rbx), %rax", "480fb603")):
                with self.subTest(tool=tool, instruction=instruction):
                    obj, log = self.invoke(tool, b".text\n" + instruction, 512)
                    self.assertEqual(log, b"assembled\r\n")
                    # Raw size and pointer in the first COFF section (.text).
                    size, raw = unpack_from("<II", obj, 20 + 16)
                    self.assertEqual(obj[raw:raw+size], bytes.fromhex(encoding))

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
        output, log = self.invoke("bootstrap", b"x" * (448*1024+1),
                                  16*1024, status=1)
        self.assertEqual(output, b"")
        self.assertEqual(log, b"line 1, column 458753: input limit\r\n")

        malformed = SECOND.replace(b"retq", b"nope")
        self.assertEqual(self.invoke("bootstrap", malformed, 16*1024, status=1),
                         self.invoke("as", malformed, 16*1024, status=1))


if __name__ == "__main__":
    unittest.main(verbosity=2)
