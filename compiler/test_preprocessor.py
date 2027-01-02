"""Exercise the production compiler's integrated preprocessing path.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import host
import full_parts


HERE = Path(__file__).resolve().parent


class PreprocessorChecks(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)

    def source(self, name, contents):
        path = self.work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(contents)
        return path

    def build(self, source, output):
        return subprocess.run(
            [sys.executable, "-B", HERE / "linux.py", "-o", output,
             "-I", self.work / "include", source],
            capture_output=True, timeout=60)

    def answer(self, program):
        with tempfile.TemporaryFile() as result:
            descriptor = result.fileno()
            run = subprocess.run([program, str(descriptor)], pass_fds=(descriptor,),
                                 capture_output=True, timeout=10)
            result.seek(0)
            self.assertEqual((run.returncode, run.stdout, run.stderr), (0, b"", b""))
            return result.read()

    def compile_cc(self, options=()):
        compiler = self.work / "CC"
        subprocess.run([*host.command("clang", compiler), *options], check=True,
                       env=host.clang_environment())
        return compiler

    def compile_counted_cc(self):
        compiler = self.work / "COUNTED-CC"
        source = self.work / "full.c"
        full_parts.write_source(source)
        runtime = HERE.parent / "experiments" / "ld" / "bootstrap_host.c"
        subprocess.run(
            ["clang", host.NO_DEFAULT_CONFIG, *host.CFLAGS, source, runtime,
             "-o", compiler], check=True, env=host.clang_environment())
        return compiler

    def test_counted_profile_keeps_eight_headers_and_40960_source_bytes(self):
        compiler = self.compile_counted_cc()

        def framed(count):
            root = b"".join(f'#include "h{i}.h"\n'.encode() for i in range(count))
            root += b"long program_main(void) { return 42; }\n\x1eH\n"
            return root + b"".join(
                f"h{i}.h\n".encode() + b"#pragma once\n\x1e" for i in range(count))

        accepted = subprocess.run(
            [compiler, "32768", "8192"], input=framed(8),
            capture_output=True, timeout=10)
        self.assertEqual(accepted.returncode, 0, accepted.stderr.decode())
        refused = subprocess.run(
            [compiler, "32768", "8192"], input=framed(9),
            capture_output=True, timeout=10)
        self.assertEqual(refused.returncode, 1)
        self.assertIn(b"header limit\r\n", refused.stderr)

        overflow = subprocess.run(
            [compiler, "32768", "8192"], input=b" " * 40961,
            capture_output=True, timeout=10)
        self.assertEqual(overflow.returncode, 1)
        self.assertEqual(overflow.stderr, b"byte 40960 - workspace full\r\n")

    def test_hosted_storage_capacity_accepts_exact_and_refuses_one_over(self):
        compiler = self.compile_cc(("-DCC_HOST_STORAGE=8388608",))
        command = [compiler, "32768", "8192"]
        fit = (b"static unsigned char bytes[8388608];"
               b"long program_main(void) { return 42; }")
        accepted = subprocess.run(command, input=fit, capture_output=True, timeout=10)
        self.assertEqual(accepted.returncode, 0, accepted.stderr.decode())
        self.assertIn(b" .zero 8388608\n", accepted.stdout)

        overflow = fit.replace(b"8388608", b"8388609")
        refused = subprocess.run(command, input=overflow, capture_output=True, timeout=10)
        self.assertEqual((refused.returncode, refused.stdout, refused.stderr),
                         (1, b"", b"byte 21 - storage limit\r\n"))

        retried = subprocess.run(command, input=fit, capture_output=True, timeout=10)
        self.assertEqual((retried.returncode, retried.stdout, retried.stderr),
                         (0, accepted.stdout, accepted.stderr))

    def test_two_guarded_configurations_compile_and_run_independently(self):
        self.source("include/left.h", b"#include <shared.h>\n")
        self.source("include/right.h", b"#include <shared.h>\n")
        self.source("include/VALUE.h", b"/* Macro names in quoted text stay literal. */\n")
        self.source(
            "include/shared.h",
            b"#ifndef SHARED_H\n"
            b"#define SHARED_H\n"
            b"#ifdef UNUSED_CONFIGURATION\n"
            b"#include <missing.h>\n"
            b"#undef VALUE\n"
            b"#define VALUE 99\n"
            b'"VALUE #endif"\n'
            b"#frobnicate ignored\n"
            b"#else\n"
            b"/* VALUE in a comment is not a replacement site. */\n"
            b"long RESULTING(void) { return RESULT; }\n"
            b"#endif\n"
            b"#endif\n")
        body = (b'#include "VALUE.h"\n#include <left.h>\n#include <right.h>\n'
                b"long program_main(void) { return RESULTING(); }\n")
        variants = (
            (b"#define VALUE 41\n#define STEP VALUE\n#define RESULT STEP\n", b"0000000000000029\n"),
            (b"#define VALUE 41\n#undef VALUE\n#define VALUE 42\n"
             b"#define STEP VALUE\n#define RESULT STEP\n", b"000000000000002a\n"),
        )
        for index, (configuration, expected) in enumerate(variants):
            with self.subTest(configuration=index):
                source = self.source(f"variant-{index}.c", configuration + body)
                output = self.work / f"program-{index}"
                built = self.build(source, output)
                self.assertEqual(built.returncode, 0, built.stderr.decode())
                self.assertEqual(self.answer(output), expected)

    def test_nested_failures_preserve_the_program_and_corrected_retry(self):
        inner = self.source(
            "inner.h",
            b"#ifndef INNER_H\n#define INNER_H\n"
            b"long selected(void) { return VALUE; }\n#endif\n")
        self.source(
            "outer.h",
            b"#ifndef OUTER_H\n#define OUTER_H\n#include \"inner.h\"\n#endif\n")
        root = self.source(
            "root.c",
            b"#define VALUE 41\n#define ENABLED\n#include \"outer.h\"\n"
            b"long program_main(void) { return selected(); }\n")
        output = self.work / "program"
        built = self.build(root, output)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        saved = output.read_bytes()
        self.assertEqual(self.answer(output), b"0000000000000029\n")

        inner.write_bytes(b"#ifdef ENABLED\n#frobnicate active\n#endif\n")
        invalid = self.build(root, output)
        self.assertNotEqual(invalid.returncode, 0)
        evidence = Path(invalid.stdout.decode().strip())
        self.assertEqual((evidence / "0.cc.log").read_bytes(),
                         f"{inner}:2 - unsupported directive\r\n".encode())
        self.assertEqual(output.read_bytes(), saved)
        self.assertEqual(self.answer(output), b"0000000000000029\n")

        inner.write_bytes(b"#ifndef INNER_H\n#define INNER_H\n#endif\n#endif\n")
        mismatched = self.build(root, output)
        self.assertNotEqual(mismatched.returncode, 0)
        evidence = Path(mismatched.stdout.decode().strip())
        self.assertEqual((evidence / "0.cc.log").read_bytes(),
                         f"{inner}:4 - unmatched conditional\r\n".encode())
        self.assertEqual(output.read_bytes(), saved)

        inner.write_bytes(b"#ifndef INNER_H\n#define INNER_H\n")
        unterminated = self.build(root, output)
        self.assertNotEqual(unterminated.returncode, 0)
        evidence = Path(unterminated.stdout.decode().strip())
        self.assertEqual((evidence / "0.cc.log").read_bytes(),
                         f"{inner}:3 - unterminated conditional\r\n".encode())
        self.assertEqual(output.read_bytes(), saved)

        root.write_bytes(
            b"#define VALUE 41\n#undef VALUE\n#define VALUE 42\n"
            b"#define ENABLED\n#include \"outer.h\"\n"
            b"long program_main(void) { return selected(); }\n")
        inner.write_bytes(
            b"#ifndef INNER_H\n#define INNER_H\n"
            b"long selected(void) { return VALUE; }\n#endif\n")
        retried = self.build(root, output)
        self.assertEqual(retried.returncode, 0, retried.stderr.decode())
        self.assertEqual(self.answer(output), b"000000000000002a\n")

    def test_recursive_expansion_and_unsupported_active_forms_are_bounded(self):
        compiler = self.compile_cc()
        definitions = b"".join(
            f"#define M{index} M{index + 1}\n".encode() for index in range(17))
        deep = self.source(
            "deep.c", definitions +
            b"#define M17 42\nlong program_main(void) { return M0; }\n")
        expanded = subprocess.run(
            [compiler, "32768", "8192", "--source", deep],
            capture_output=True, timeout=10)
        self.assertEqual(expanded.returncode, 1)
        self.assertIn(b"macro expansion limit\r\n", expanded.stderr)
        self.assertTrue(expanded.stderr.startswith(str(deep).encode() + b":"))

        rejected = (
            (b"#define CALL(x) x\nlong program_main(void) { return 1; }\n",
             b"function-like macro unsupported"),
            (b"#if 1\nlong program_main(void) { return 1; }\n#endif\n",
             b"unsupported directive"),
        )
        for index, (source, reason) in enumerate(rejected):
            path = self.source(f"unsupported-{index}.c", source)
            with self.subTest(reason=reason):
                result = subprocess.run(
                    [compiler, "32768", "8192", "--source", path],
                    capture_output=True, timeout=10)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, b"")
                self.assertEqual(result.stderr, str(path).encode() + b":1 - " + reason + b"\r\n")

    def test_unused_invalid_replacement_rejects_counted_source_and_retry(self):
        compiler = self.compile_cc()
        framing = b"\x1eH\nunused.h\n\x1e"
        invalid = (
            (b"#define VALUE /* unterminated\n", b"byte 14 - unterminated comment\r\n"),
            (b"#define VALUE 1--2\n", b"byte 15 - unsupported operator\r\n"),
        )
        for definition, diagnostic in invalid:
            with self.subTest(definition=definition):
                source = (definition +
                          b"long program_main(void) { return 41; }\n" + framing)
                refused = subprocess.run(
                    [compiler, "32768", "4096"], input=source,
                    capture_output=True, timeout=10)
                self.assertEqual((refused.returncode, refused.stdout, refused.stderr),
                                 (1, b"", diagnostic))

        corrected = (b"#define VALUE 42 /* closed */\n#define STEP ++\n"
                     b"long program_main(void) { unsigned v=0;"
                     b"for(unsigned i=0;i<1;STEP i)v+=VALUE;return v; }\n" + framing)
        retried = subprocess.run(
            [compiler, "32768", "4096"], input=corrected,
            capture_output=True, timeout=10)
        self.assertEqual(retried.returncode, 0, retried.stderr.decode())
        self.assertIn(b" movq $42, %rax\n", retried.stdout)

    def test_directive_block_comments_are_trivia(self):
        source = self.source(
            "comments.c",
            b"# /* comment */ define FLAG 1\n"
            b"#ifdef FLAG /* comment */\n"
            b"#undef FLAG /* comment */\n"
            b"#ifndef FLAG /* comment */\n"
            b"# /* comment */ define VALUE 42 /* comment */\n"
            b"#else /* comment */\n"
            b"#define VALUE 99\n"
            b"#endif /* comment */\n"
            b"#endif /* comment */\n"
            b"long program_main(void) { return VALUE; }\n")
        output = self.work / "comments"
        built = self.build(source, output)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.answer(output), b"000000000000002a\n")

    def test_function_lookahead_crosses_directives_and_nested_headers(self):
        root = self.source(
            "inside.c",
            b"#define SELECTED\n"
            b"long program_main(void) {\n"
            b"#ifdef SELECTED\n"
            b"    return 1 +\n"
            b'#include "wrapped.h"\n'
            b"    ;\n"
            b"#else\n"
            b'#include "missing.h"\n'
            b"#endif\n"
            b"}\n")
        self.source("wrapped.h", b'#include "operand.h"\n')
        operand = self.source("operand.h", b"#ifndef UNUSED\n41\n#else\n99\n#endif\n")
        output = self.work / "program"
        built = self.build(root, output)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.answer(output), b"000000000000002a\n")
        saved = output.read_bytes()

        operand.write_bytes(b"#ifndef UNUSED\nunknown\n#else\n99\n#endif\n")
        refused = self.build(root, output)
        self.assertNotEqual(refused.returncode, 0)
        evidence = Path(refused.stdout.decode().strip())
        self.assertEqual((evidence / "0.cc.log").read_bytes(),
                         f"{operand}:2 - unknown name\r\n".encode())
        self.assertEqual((evidence / "0.s").read_bytes(), b"")
        self.assertEqual(output.read_bytes(), saved)

        operand.write_bytes(b"#ifndef UNUSED\n40\n#else\n99\n#endif\n")
        retried = self.build(root, output)
        self.assertEqual(retried.returncode, 0, retried.stderr.decode())
        self.assertEqual(self.answer(output), b"0000000000000029\n")

    def test_adjacent_header_start_and_root_end_keep_distinct_diagnostics(self):
        root = self.source(
            "ends-at-include.c",
            b"long program_main(void) {\n    return\n"
            b'#include "tail.h"\n')
        header = self.source("tail.h", b"42; }")
        output = self.work / "program"
        built = self.build(root, output)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.answer(output), b"000000000000002a\n")
        saved = output.read_bytes()

        for contents, diagnostic in (
            (b"unknown", f"{header}:1 - unknown name\r\n"),
            (b"42", f"{root}:4 - unexpected token\r\n"),
        ):
            with self.subTest(contents=contents):
                header.write_bytes(contents)
                refused = self.build(root, output)
                self.assertNotEqual(refused.returncode, 0)
                evidence = Path(refused.stdout.decode().strip())
                self.assertEqual((evidence / "0.cc.log").read_bytes(), diagnostic.encode())
                self.assertEqual(output.read_bytes(), saved)

        header.write_bytes(b"42; }")
        retried = self.build(root, output)
        self.assertEqual(retried.returncode, 0, retried.stderr.decode())
        self.assertEqual(output.read_bytes(), saved)


if __name__ == "__main__":
    unittest.main()
