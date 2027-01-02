"""Exercise production CC's optional whole-tree preprocessing mode.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
import json
import os
from shutil import copytree
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


HERE = Path(__file__).resolve().parent


class FullPreprocessChecks(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.work = Path(workspace.name)
        self.output = self.work / "cc.i"

    def preprocess(self, source=HERE / "cc.c", options=()):
        return subprocess.run(
            [sys.executable, "-B", HERE / "linux.py", "-E", "-o", self.output,
             *options, source],
            capture_output=True, timeout=120)

    def hosted_root(self):
        root = self.work / "hosted.c"
        # The compiler-sized target uses capacities beyond the enumerator range.
        root.write_bytes(
            b"#define CC_HOSTED\n"
            b"#define CC_HOST_SPACE 4194304\n"
            b"#define CC_HOST_OUTPUT 2097152\n"
            b"#define CC_HOST_LOG 262144\n"
            b"#define CC_HOST_FUNCTIONS 256\n"
            b"#define CC_HOST_NODES 1024\n"
            b"#define CC_HOST_DEPTH 24\n"
            b"#define CC_HOST_OBJECTS 128\n"
            b"#define CC_HOST_STORAGE 8388608\n"
            b'#include "cc.c"\n')
        return root

    def test_hosted_root_preprocesses_ordinary_entry_and_its_full_closure(self):
        root = self.hosted_root()
        result = self.preprocess(root, options=("-I", HERE))
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        evidence = Path(result.stdout.decode().strip())
        report = json.loads((evidence / "report.json").read_text())
        translation, = report["translations"]
        self.assertEqual(translation["compiler"], "CC")
        self.assertEqual(translation["source"], str(root))
        self.assertEqual(tuple(Path(row["path"]).relative_to(HERE).as_posix()
                               for row in translation["headers"]), (
            "cc.c", "profile_full.h", "full/preamble.inc", "host_limits.h",
            "host_state.h", "full/state.inc", "full/streamhead.inc", "host_put.h",
            "full/streams.inc", "full/tokens.inc", "host_headers.h",
            "full/headers.inc", "host_preprocessor.h", "full/preprocessor.inc",
            "full/names.inc", "parts/integers.inc", "full/nodes.inc",
            "host_recordstate.h", "full/records.inc", "host_enum.h",
            "host_enumstore.h", "full/enums.inc", "full/locals.inc",
            "full/storage.inc", "full/parameters.inc", "full/statements.inc",
            "full/parser.inc", "full/amd64.inc", "full/functions.inc",
            "full/translate.inc",
        ))
        output = self.output.read_bytes()
        self.assertIn(b"static uint8_t workspace [ 4194304 ] ;", output)
        self.assertIn(b"static uint8_t diagnostics [ 262144 ] ;", output)
        self.assertIn(b"used >= 2097152", output)
        self.assertIn(b"static uint64_t names [ 256 ] ;", output)
        self.assertIn(b"static uint8_t op [ 1024 ] ;", output)
        self.assertIn(b"depth == 24", output)
        self.assertIn(b"objects == ( 128 ? 128 : 16 )", output)
        self.assertIn(b"offset > 8388608 || bytes > 8388608 - offset", output)
        self.assertIn(b"static void preprocess_translation ( void )", output)
        self.assertNotIn(b"CC_HOST_", output)
        for source, flags in ((root, ("-I", HERE)), (self.output, ())):
            checked = subprocess.run(
                [os.environ.get("CLANG", "clang"), "--no-default-config", "-std=c23",
                 "-Wall", "-Wextra", "-Werror", "-fsyntax-only", *flags, source],
                capture_output=True, timeout=30)
            self.assertEqual(checked.returncode, 0, checked.stderr.decode())

    def test_small_seed_refuses_the_hosted_root_at_its_object_bound(self):
        root = self.hosted_root()
        self.output.write_bytes(b"previous output\n")
        result = subprocess.run(
            [sys.executable, "-B", HERE / "linux.py", "--stream", "-o", self.output,
             "-I", HERE, root], capture_output=True, timeout=120)
        self.assertNotEqual(result.returncode, 0)
        state = HERE / "full/state.inc"
        self.assertIn(b"internal_linkage[FUNCTIONS]", state.read_bytes().splitlines()[55])
        evidence = Path(result.stdout.decode().strip())
        self.assertEqual((evidence / "0.cc.log").read_bytes(),
                         f"{state}:56 - object limit\r\n".encode())
        self.assertEqual((evidence / "0.source").read_bytes(), root.read_bytes())
        self.assertEqual((evidence / "0.s").read_bytes(), b"")
        self.assertEqual(self.output.read_bytes(), b"previous output\n")
        report = json.loads((evidence / "report.json").read_text())
        self.assertEqual(report["mode"], "compile")
        translation, = report["translations"]
        self.assertEqual(tuple(Path(row["path"]).relative_to(HERE).as_posix()
                               for row in translation["headers"]), (
            "cc.c", "profile_full.h", "full/preamble.inc", "host_limits.h",
            "host_state.h", "full/state.inc",
        ))

    def test_real_entry_resolves_its_active_source_tree(self):
        result = self.preprocess()
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        evidence = Path(result.stdout.decode().strip())
        report = json.loads((evidence / "report.json").read_text())
        self.assertEqual(report["mode"], "preprocess")
        self.assertEqual(report["translations"][0]["compiler"], "CC")
        translation = report["translations"][0]
        expected = (
            "profile_base.h", "parts/streams.inc", "parts/tokens.inc",
            "parts/headers.inc", "parts/names.inc", "parts/integers.inc",
            "parts/nodes.inc", "parts/records.inc", "parts/enums.inc",
            "parts/locals.inc", "parts/storage.inc",
            "parts/parameters.inc", "parts/statements.inc", "parts/parser.inc",
            "parts/amd64.inc", "parts/functions.inc", "parts/translate.inc",
        )
        self.assertEqual(tuple(Path(row["path"]).relative_to(HERE).as_posix()
                               for row in translation["headers"]), expected)
        source_offsets = [row["source_offset"] for row in translation["headers"]]
        expected_offsets = []
        source_end = (HERE / "cc.c").stat().st_size
        for relative in expected:
            expected_offsets.append(source_end)
            source_end += (HERE / relative).stat().st_size
        self.assertEqual(source_offsets, expected_offsets)
        self.assertTrue(any(offset < 65536 for offset in source_offsets))
        self.assertTrue(any(offset > 65536 for offset in source_offsets))
        source_bytes = (HERE / "cc.c").stat().st_size
        source_bytes += sum(row["bytes"] for row in translation["headers"])
        self.assertEqual(translation["preprocessing"], {
            "file_rows": 1 + len(expected),
            "source_bytes": source_bytes,
            "output_bytes": self.output.stat().st_size,
            "workspace_peak_bytes": source_bytes + self.output.stat().st_size,
        })

        output = self.output.read_bytes()
        representatives = (
            b"typedef unsigned char uint8_t",
            b"SPACE = 40960",
            b"static void text",
            b"static void next",
            b"static unsigned name",
            b"static void lower",
            b"long stream_main",
        )
        positions = [output.index(value) for value in representatives]
        self.assertEqual(positions, sorted(positions))
        self.assertNotIn(b"CC_HOST_SPACE", output)
        self.assertNotIn(b"enum_names", output)
        self.assertNotIn(b"#include", output)
        self.assertNotIn(b"#ifdef", output)
        checked = subprocess.run(
            [os.environ.get("CLANG", "clang"), "--no-default-config", "-std=c23",
             "-Wall", "-Wextra", "-Werror", "-fsyntax-only", self.output],
            capture_output=True, timeout=30)
        self.assertEqual(checked.returncode, 0, checked.stderr.decode())

    def test_active_edit_changes_only_its_tokens_and_inactive_edit_is_inert(self):
        original = self.preprocess()
        self.assertEqual(original.returncode, 0, original.stderr.decode())
        baseline = self.output.read_bytes()

        target = self.work / "target"
        copytree(HERE, target, ignore=lambda _path, names: {
            name for name in names if name == "__pycache__"
        })
        limits = target / "parts" / "streams.inc"
        fixed = limits.read_bytes()
        limits.write_bytes(fixed.replace(b"SPACE = 40960", b"SPACE = 40961"))
        changed = self.preprocess(target / "cc.c")
        self.assertEqual(changed.returncode, 0, changed.stderr.decode())
        self.assertIn(b"SPACE = 40961", self.output.read_bytes())
        self.assertNotEqual(self.output.read_bytes(), baseline)

        limits.write_bytes(fixed)
        hosted = target / "full" / "tokens.inc"
        hosted.write_bytes(hosted.read_bytes() + b"\n#define INACTIVE_SENTINEL 73\n")
        inert = self.preprocess(target / "cc.c")
        self.assertEqual(inert.returncode, 0, inert.stderr.decode())
        self.assertEqual(self.output.read_bytes(), baseline)

    def test_multiline_comment_preserves_directive_location_and_retry(self):
        header = self.work / "x.h"
        contents = b"#define ANSWER 42\n"
        for name, ending in (("lf", b"\n"), ("crlf", b"\r\n"), ("cr", b"\r")):
            with self.subTest(ending=name):
                root = self.work / f"comment-{name}.c"
                root.write_bytes(
                    b"typedef unsigned u; /*x" + ending +
                    b"*/#include \"x.h\"\n"
                    b"long selected = ANSWER;\n")
                header.write_bytes(contents)
                built = self.preprocess(root)
                self.assertEqual(built.returncode, 0, built.stderr.decode())
                baseline = self.output.read_bytes()
                self.assertEqual(baseline, b"typedef unsigned u ; long selected = 42 ;\n")
                evidence = Path(built.stdout.decode().strip())
                report = json.loads((evidence / "report.json").read_text())
                acquired, = report["translations"][0]["headers"]
                self.assertEqual((Path(acquired["path"]), acquired["source_offset"],
                                  acquired["bytes"]), (header, len(root.read_bytes()), len(contents)))

                header.unlink()
                refused = self.preprocess(root)
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn(f"{root}:2 - missing header\r\n".encode(), refused.stderr)
                self.assertEqual(self.output.read_bytes(), baseline)

                header.write_bytes(contents)
                retried = self.preprocess(root)
                self.assertEqual(retried.returncode, 0, retried.stderr.decode())
                self.assertEqual(self.output.read_bytes(), baseline)

    def test_missing_nested_part_preserves_output_and_restore_retries_cleanly(self):
        target = self.work / "target"
        copytree(HERE, target, ignore=lambda _path, names: {
            name for name in names if name == "__pycache__"
        })
        root = target / "cc.c"
        built = self.preprocess(root)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        baseline = self.output.read_bytes()

        part = target / "parts" / "tokens.inc"
        retained = part.read_bytes()
        part.unlink()
        refused = self.preprocess(root)
        self.assertNotEqual(refused.returncode, 0)
        expected = f"{target / 'profile_base.h'}:5 - missing header\r\n".encode()
        self.assertIn(expected, refused.stderr)
        self.assertEqual(self.output.read_bytes(), baseline)
        evidence = Path(refused.stdout.decode().strip())
        report = json.loads((evidence / "report.json").read_text())
        trace = [Path(row["path"]).relative_to(target).as_posix()
                 for row in report["translations"][0]["headers"]]
        self.assertEqual(trace[-1], "parts/streams.inc")
        self.assertNotIn("parts/tokens.inc", trace)

        part.write_bytes(retained)
        retried = self.preprocess(root)
        self.assertEqual(retried.returncode, 0, retried.stderr.decode())
        self.assertEqual(self.output.read_bytes(), baseline)

    def test_preprocessed_destinations_refuse_one_short_and_retry(self):
        built = self.preprocess()
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        baseline = self.output.read_bytes()
        evidence = Path(built.stdout.decode().strip())
        success_log = (evidence / "0.cc.log").read_bytes()

        exact = self.preprocess(options=("--assembly-limit", str(len(baseline)),
                                         "--diagnostic-limit", str(len(success_log))))
        self.assertEqual(exact.returncode, 0, exact.stderr.decode())
        self.assertEqual(self.output.read_bytes(), baseline)

        short_output = self.preprocess(options=("--assembly-limit", str(len(baseline) - 1),))
        self.assertNotEqual(short_output.returncode, 0)
        self.assertIn(b"output full\r\n", short_output.stderr)
        self.assertEqual(self.output.read_bytes(), baseline)

        short_log = self.preprocess(options=("--diagnostic-limit", str(len(success_log) - 1),))
        self.assertNotEqual(short_log.returncode, 0)
        self.assertEqual(self.output.read_bytes(), baseline)

        retried = self.preprocess()
        self.assertEqual(retried.returncode, 0, retried.stderr.decode())
        self.assertEqual(self.output.read_bytes(), baseline)

    def test_preprocessing_tokens_use_c23_maximal_munch(self):
        source = self.work / "tokens.c"
        source.write_bytes(
            b"typedef int wchar_t;\n"
            b"typedef unsigned short char16_t;\n"
            b"typedef unsigned int char32_t;\n"
            b"typedef unsigned char char8_t;\n"
            b"wchar_t *wide_string = L\"wide\";\n"
            b"char16_t *short_string = u\"short\";\n"
            b"char32_t *long_string = U\"long\";\n"
            b"char8_t *byte_string = u8\"byte\";\n"
            b"int characters = L'x' + u'y' + U'z' + u8'q';\n"
            b"double numbers=.1+1e+2+0x1p-2+1'000;\n"
            b"long variadic(long first, ...);\n"
            b"long digraphs<:1:> = <% 0 %>;\n"
            b"struct point { long x; };\n"
            b"long punctuation(struct point *p, long *q, long a, long b) {\n"
            b"  a++; b--; a <<= 1; b >>= 1; a += b; a -= b;\n"
            b"  a *= b; a /= b; a %= b; a &= b; a ^= b; a |= b;\n"
            b"  return p->x + (a == b ? a : b) + (a != b) +\n"
            b"    (a <= b) + (a >= b) + (a && b) + (a || b) +\n"
            b"    (a << 1) + (b >> 1) + a - -b + a + +b + a / /* gap */ *q;\n"
            b"}\n")
        built = self.preprocess(source)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        output = self.output.read_bytes()
        for token in (b"L\"wide\"", b"u\"short\"", b"U\"long\"", b"u8\"byte\"",
                      b"L'x'", b"u'y'", b"U'z'", b"u8'q'", b".1", b"1e+2",
                      b"0x1p-2", b"1'000", b"++", b"--", b"<<=", b">>=",
                      b"->", b"==", b"!=", b"<=", b">=", b"&&", b"||",
                      b"<<", b">>", b"...", b"<:", b":>", b"<%", b"%>"):
            with self.subTest(token=token):
                self.assertIn(token, output)
        for boundary in (b"numbers = .1", b"a - - b", b"a + + b", b"a / * q"):
            with self.subTest(boundary=boundary):
                self.assertIn(boundary, output)
        checked = subprocess.run(
            [os.environ.get("CLANG", "clang"), "--no-default-config", "-std=c23",
             "-Wall", "-Wextra", "-Werror", "-fsyntax-only", self.output],
            capture_output=True, timeout=30)
        self.assertEqual(checked.returncode, 0, checked.stderr.decode())

    def test_wide_macro_offsets_expand_on_both_sides_of_65536(self):
        for offset in (65535, 65536):
            with self.subTest(offset=offset):
                prefix = b"/*" + b"x" * (offset - 13) + b"*/\n"
                source = self.work / f"wide-{offset}.c"
                source.write_bytes(prefix + b"#define FAR_VALUE 42\n"
                                   b"long selected = FAR_VALUE;\n")
                self.assertEqual(source.read_bytes().index(b"FAR_VALUE"), offset)
                built = self.preprocess(source)
                self.assertEqual(built.returncode, 0, built.stderr.decode())
                self.assertEqual(self.output.read_bytes(), b"long selected = 42 ;\n")

    def test_hosted_file_table_accepts_31_headers_and_refuses_the_32nd(self):
        tree = self.work / "files"
        tree.mkdir()
        for index in range(32):
            (tree / f"h{index:02d}.h").write_bytes(
                f"long header_{index:02d};\n".encode())
        root = tree / "root.c"

        def select(count):
            root.write_bytes(b"".join(
                f'#include "h{index:02d}.h"\n'.encode() for index in range(count)))

        select(31)
        exact = self.preprocess(root)
        self.assertEqual(exact.returncode, 0, exact.stderr.decode())
        baseline = self.output.read_bytes()
        evidence = Path(exact.stdout.decode().strip())
        report = json.loads((evidence / "report.json").read_text())
        self.assertEqual(report["translations"][0]["preprocessing"]["file_rows"], 32)
        self.assertIn(b"long header_30 ;", baseline)

        select(32)
        refused = self.preprocess(root)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn(f"{root}:32 - header limit\r\n".encode(), refused.stderr)
        self.assertEqual(self.output.read_bytes(), baseline)

        select(31)
        retried = self.preprocess(root)
        self.assertEqual(retried.returncode, 0, retried.stderr.decode())
        self.assertEqual(self.output.read_bytes(), baseline)

    def test_ordinary_compile_does_not_save_or_reread_preprocessed_text(self):
        source = self.work / "small.c"
        source.write_bytes(b"long program_main(void) { return 42; }\n")
        program = self.work / "program"
        built = subprocess.run(
            [sys.executable, "-B", HERE / "linux.py", "-o", program, source],
            capture_output=True, timeout=120)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        evidence = Path(built.stdout.decode().strip())
        report = json.loads((evidence / "report.json").read_text())
        self.assertEqual(report["mode"], "compile")
        self.assertNotIn("preprocessing", report["translations"][0])
        translate = next(row for row in report["stages"] if row["stage"] == "translate 0")
        self.assertNotIn("--preprocess", translate["argv"])
        self.assertFalse(any(name.endswith(".i") for name in report["artifacts"]))
        with tempfile.TemporaryFile() as result:
            run = subprocess.run([program, str(result.fileno())], pass_fds=(result.fileno(),),
                                 timeout=10)
            result.seek(0)
            self.assertEqual((run.returncode, result.read()),
                             (0, b"000000000000002a\n"))


if __name__ == "__main__":
    unittest.main()
