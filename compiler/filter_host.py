"""compiler/filter_host.py | Host controls for FILTER in test_compiler.py.

See filter.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
from itertools import permutations
import subprocess

from bootstrap_test import builder
from ld.direct import counted
import filter_proof as proof
from stream_checks import StreamChecks


class FilterChecks(StreamChecks):
    def test_filter_lower_from_typed_rows_without_lexer_or_locals(self):
        normal, log = self.invoke("bootstrap", proof.CALLER, 32768)
        seen = subprocess.run([self.work / "check-ir", "--filter", proof.CALLER],
                              capture_output=True, timeout=10, check=True)
        self.assertEqual((seen.stdout, seen.stderr), (normal, log[:log.index(b"source=")]))

    def test_filter_separate_host_translations_and_stream_status(self):
        # A separate host C implementation checks both original source files.
        cc = [builder.seed.PORT.cpu.compiler()[0], "-std=c23", "-Wall", "-Wextra",
              "-Werror", "-Wno-unknown-pragmas", "-O2"]
        for step, src in enumerate((proof.HELPER, proof.EDIT), 1):
            helper = self.work / "transform.c"
            helper.write_bytes(src)
            exe = self.work / "filter"
            subprocess.run([*cc, proof.HERE / "filter.c", helper, proof.HERE / "check_filter.c",
                            "-o", exe], check=True)
            for data in (b"", proof.SAMPLE, bytes(range(256)), proof.BLOCK):
                n = len(data)
                expected = proof.answer(data, step)
                for capacity, fault, status, count, reads, writes in (
                        (n, -1, 0, n, n+1, n), (n, n, 2, n, n+1, n),
                        (n//2, -1, 2 if n else 0, n//2, n//2+1, n//2+bool(n))):
                    result = subprocess.run([exe, str(capacity), str(fault)], input=data,
                                            capture_output=True, timeout=10)
                    self.assertEqual((result.returncode, result.stdout, result.stderr),
                                     (status, expected[:count], f"{reads} {writes}\n".encode()))

    def test_filter_target_bytes_and_independent_placements(self):
        objects = {}
        for key in "SAHD":
            text = proof.RUNTIME
            if key != "S":
                text, log = self.invoke("bootstrap", proof.SOURCES[key], 32768)
                if key == "A":
                    self.assertIn(b"external transform byte=468 argument=unsigned char "
                                  b"result=unsigned char\r\n", log)
                    self.assertIn(b"frame=64 ", log)
                    self.assertIn(b"peak_nodes=46\r\n", log)
            objects[key], _ = self.invoke("as", text, 4096)
            proof.check_object(key, objects[key])
            with self.assertRaises(ValueError):
                proof.check_object(key, objects[key][:101] + b"!" + objects[key][102:])
        for step, helper in enumerate("HD", 1):
            image = proof.expected_image(objects["S"], step)
            for order in permutations(("S", "A", helper)):
                linked, _ = self.invoke("ld", counted(*(objects[n] for n in order)), 4096)
                self.assertEqual(image, linked)

    def test_filter_diagnostics_lifetimes_and_retry(self):
        # The same instance must also discard slot types and readiness on failure.
        args = [self.work / "check-ir"]
        good, log = self.invoke("bootstrap", proof.CALLER, 32768)
        messages = bytearray(log + b"exit 0\n")
        args.extend(["32768,4096", proof.CALLER])
        for source, at, why in proof.invalid():
            with self.subTest(reason=why, byte=at):
                message = f"byte {at} - {why}\r\n".encode()
                self.assertEqual(self.invoke("bootstrap", source, 32768, 4096, 1), (b"", message))
                args.extend(["32768,4096", source])
                messages.extend(message + b"exit 1\n")
        result = subprocess.run([*args, "32768,4096", proof.CALLER], capture_output=True,
                                timeout=10, check=True)
        self.assertEqual((result.stdout, result.stderr), (good*2, messages + log + b"exit 0\n"))

    def test_local_slots_compare_and_bounds(self):
        # Seven byte elements and the parameter fill all eight fixed slots.
        fit = (b"long f(long p){unsigned char a[7];a[6]=p;return a[6];}"
               b"long program_main(void){return f(511);}")
        asm, _ = self.invoke("bootstrap", fit, 4096)
        self.assertIn(b" movq %rax, -64(%rbp)\n", asm)
        self.assertIn(b" movq -64(%rbp), %rax\n", asm)
        self.assertEqual(self.invoke("bootstrap", fit.replace(b"[7]", b"[8]"), 4096, 4096, 1),
                         (b"", b"byte %d - local limit\r\n" % fit.index(b"a[")))
        signed = b"long program_main(void){return 1 + 1 < 3 ? 1 : 0;}"
        unsigned = b"long program_main(void){return -1 < 1u;}"
        for src, op, answer in ((signed, b"setl", 1), (unsigned, b"setb", 0)):
            asm, _ = self.invoke("bootstrap", src, 4096)
            self.assertIn(b" " + op + b" %al\n", asm)
            self.assertIn(b"ret i64 %d" % answer, self.clang_ir(src))

    def test_statement_rows_fit_refuse_and_retry(self):
        # Three initializer rows, two per assignment, two in the return.
        prefix = b"long program_main(void){long x=1;" + b"x=x;"*61
        fit = prefix + b"return -x;}"
        over = prefix + b"x=x;return -x;}"
        assembly, log = self.invoke("bootstrap", fit, 32768)
        self.assertIn(b"peak_nodes=127\r\n", log)
        self.assertEqual(assembly.count(b" movq %rax, -8(%rbp)\n"), 62)
        refused = b"byte %d - IR limit\r\n" % over.rindex(b"x")
        result = subprocess.run([self.work / "check-ir", "32768,4096", fit,
                                 "32768,4096", over, "32768,4096", fit],
                                capture_output=True, timeout=10, check=True)
        self.assertEqual(result.stdout, assembly*2)
        self.assertEqual(result.stderr, log + b"exit 0\n" + refused + b"exit 1\n" + log + b"exit 0\n")
