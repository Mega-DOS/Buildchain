"""Exercise the public input and output streams of the native compiler.

See compiler/README.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
from pathlib import Path
import re
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "experiments/ccstream"))
from bootstrap_test import BootstrapTools, builder
from cases import pairs
import model


class Compiler(BootstrapTools):
    source = HERE / "cc.c"

    def image(self, assembly):
        obj, _ = self.invoke("as", assembly, 128 * 1024)
        image, _ = self.invoke("ld", obj, 96 * 1024)
        builder.seed.check_program(image, builder.seed.PORT.cpu, self.source)
        return image

    def clang_ir(self, source):
        return subprocess.check_output(
            [builder.seed.PORT.cpu.compiler()[0], "-std=c23", "-ffreestanding",
             "-target", "x86_64-unknown-none-elf", "-O2", "-S", "-emit-llvm",
             "-x", "c", "-", "-o", "-"], input=source)

    def test_stage_zero_builds_compiler_and_assembler_accepts_its_first_program(self):
        assembly, _ = self.invoke("cc", self.source.read_bytes(), 448 * 1024)
        self.image(assembly)
        source = b"long program_main(void) { return 29; }\n"
        assembly, _ = self.invoke("bootstrap", source, 4096)
        self.image(assembly)
        self.assertIn(b"movq $29, %rax", assembly)

    def test_first_error_has_one_physical_byte_location_and_no_assembly(self):
        prefix = b"long program_main(void) { return "
        previous = b"static long f(void) { return 3; }\r\n"
        cases = [
            (prefix + b"\xff", len(prefix), "invalid byte"),
            (b"\n/*", 1, "unterminated comment"),
            (prefix + b"4294967296u; }", len(prefix), "literal overflow"),
            (prefix + b"1--2; }", len(prefix) + 1, "unsupported operator"),
            (prefix + b"a"*32, len(prefix), "identifier limit"),
            (prefix + b"("*24 + b"0" + b")"*24 + b"; }", len(prefix)+24, "nesting limit"),
            (previous + b"long if(void) {return 5;}", len(previous)+5, "expected identifier"),
            (previous + prefix + b"missing; }", len(previous)+len(prefix), "unknown name"),
            (b" " * 8193, 8192, "source limit"),
        ]
        for source, at, why in cases:
            with self.subTest(reason=why):
                result = self.invoke("bootstrap", source, 32768, 4096, 1)
                self.assertEqual(result, (b"", f"byte {at} - {why}\r\n".encode()))

    def test_stream_failures_and_retry(self):
        source = (HERE / "witness.c").read_bytes()
        original = self.invoke("bootstrap", source, 32768)
        assembly, log = original
        for role in (1, 2, 3):
            self.assertEqual(self.invoke("bootstrap", source, 32768, 4096, 2, 9999, role),
                             (b"", b""))
        self.assertEqual(self.invoke("bootstrap", source, 32768, 4096, 1, 9),
                         (b"", b"byte 9 - read failed\r\n"))
        self.assertEqual(self.invoke("bootstrap", source, len(assembly)-1, 4096, 1),
                         (assembly[:-1], f"byte {len(source)} - output full\r\n".encode()))
        _, short = self.invoke("bootstrap", source, 32768, len(log)-1, 2)
        self.assertEqual(short, log[:-1])
        self.assertEqual(self.invoke("bootstrap", source, 32768), original)

    def test_ir_reclaimed_for_each_function_and_bounded_within_one(self):
        expr = b" + ".join([b"1"]*10)
        unit = b"static int f%d(void) { return " + expr + b"; }\n"
        main = b"long program_main(void) { return f0(); }"
        self.invoke("bootstrap", b"".join(unit % i for i in range(10)) + main, 32768)
        source = b"long program_main(void) { return " + b"1+"*64 + b"1; }"
        output, log = self.invoke("bootstrap", source, 32768, 4096, 1)
        self.assertFalse(output)
        self.assertIn(b" - IR limit\r\n", log)

    def test_output_workspace_exhaustion_precedes_publication(self):
        unit = b"static int f%d(void) { return " + b"1+"*16 + b"1; }\n"
        main = b"long program_main(void) { return f0(); }"
        source = b"".join(unit % i for i in range(20)) + main
        text, log = self.invoke("bootstrap", source, 65536, 4096, 1)
        self.assertEqual(text, b"")
        self.assertIn(b" - assembly limit", log)

    def test_only_high_bit_is_true_and_call_conversions_narrow_twice(self):
        source = (HERE / "boundary.c").read_bytes()
        self.assertIn(b"ret i64 511255", self.clang_ir(source))
        asm, _ = self.invoke("bootstrap", source, 8192)
        self.image(asm)
        self.assertEqual(model.run(asm)[0], 511255)

    def test_lp64_pair_matrix(self):
        # Clang checks the expression type before return conversion as well
        # as the final signed long. Compile independent inputs in one batch.
        rows = list(pairs())
        reference = []
        for i, (_, source, kind, _) in enumerate(rows):
            unit = source.decode() + f"static_assert(_Generic(left()+right(), {kind}: 1, default: 0));\n"
            for name in ("left", "right", "program_main"):
                unit = unit.replace(name, name + str(i))
            reference.append(unit)
        ir = self.clang_ir("".join(reference).encode())
        answers = dict(re.findall(rb"define [^\n]*@program_main(\d+)\([^}]*?ret i64 (-?\d+)", ir))
        for i, (name, source, kind, expected) in enumerate(rows):
            with self.subTest(case=name):
                self.assertEqual(int(answers[str(i).encode()]), expected)
                asm, log = self.invoke("bootstrap", source, 8192)
                self.assertIn(f"program_main expression={kind} frame=".encode(), log)
                self.assertEqual(model.run(asm)[0], expected)

    def test_mixed_conditional_widens_before_two_nested_calls(self):
        source = (HERE / "witness.c").read_bytes()
        self.assertIn(b"ret i64 4294967297", self.clang_ir(source))
        assembly, log = self.invoke("bootstrap", source, 8192)
        self.image(assembly)
        self.assertEqual(model.run(assembly)[0], 4294967297)
        self.assertIn(b"call widen", assembly)
        self.assertIn(b"call bump", assembly)
        self.assertIn(b"source-call program_main widen", log)
        self.assertIn(b"source-call program_main bump", log)
        self.assertIn(b"helpers=0", log)
        self.assertIn(f"source={len(source)} assembly={len(assembly)} ".encode(), log)
        self.assertRegex(log, rb"peak_nodes=[1-9][0-9]*\r\ncompiled\r\n$")


if __name__ == "__main__":
    unittest.main()
