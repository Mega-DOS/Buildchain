"""Run native AMD64 Linux programs through production CC.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from struct import unpack_from

if __package__:
    from . import full_parts
    from .expression_fixture import (EXTRACTED_COMPONENTS,
                                     PARSER as EXPRESSION_PARSER,
                                     SOURCE as EXPRESSION_SOURCE)
    from .output_fixture import INTERFACE, SOURCE
    from .scanner_fixture import SOURCE as SCANNER_SOURCE, SCANNER
else:
    import full_parts
    from expression_fixture import (EXTRACTED_COMPONENTS,
                                    PARSER as EXPRESSION_PARSER,
                                    SOURCE as EXPRESSION_SOURCE)
    from output_fixture import INTERFACE, SOURCE
    from scanner_fixture import SOURCE as SCANNER_SOURCE, SCANNER


HERE = Path(__file__).resolve().parent


def scanner_predicates():
    source = (HERE / "full" / "tokens.inc").read_bytes()
    begin = source.index(b"static bool letter")
    end = source.index(b"\n\nstatic void decimal_digits", begin)
    return source[begin:end] + b"\n"


class LinuxChecks(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.work = Path(workspace.name)
        self.exe = self.work / "program"

    def build(self, *sources, options=(), output=None):
        return subprocess.run([sys.executable, "-B", HERE / "linux.py", "-o", output or self.exe,
                               *options, *sources], capture_output=True, timeout=60)

    def run_program(self, data=b"", output=subprocess.PIPE, input_stream=None,
                    diagnostics=subprocess.PIPE):
        with tempfile.TemporaryFile() as result:
            fd = result.fileno()
            run = subprocess.run([self.exe, str(fd)], pass_fds=(fd,), stdin=input_stream,
                                 input=data if input_stream is None else None,
                                 stdout=output, stderr=diagnostics, timeout=10)
            result.seek(0)
            return run.returncode, run.stdout, run.stderr, result.read()

    def source(self, name, contents):
        path = self.work / name
        path.write_bytes(contents)
        return path

    def test_witness_keeps_the_high_word_of_the_result(self):
        built = self.build(HERE / "witness.c")
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000100000001\n"))

        witness = (HERE / "witness.c").read_bytes()
        edited = self.source("changed.c", witness.replace(b"1 + bump", b"2 + bump"))
        built = self.build(edited)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000100000002\n"))

    def test_full_profile_anonymous_enums_accept_explicit_capacity_values(self):
        source = self.source(
            "anonymous-enum.c",
            b"enum { SPACE = 3, OUTPUT, NODES = 9 }; enum { DEPTH = 2 };"
            b"long program_main(void){return SPACE*1000+OUTPUT*100+NODES*10+DEPTH;}")
        built = self.build(source)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000da4\n"))

    def test_full_profile_self_source_frontier_is_pinned(self):
        full_source = full_parts.source()
        self.assertEqual(full_source.index(b"[29]"), 1882)
        source = self.source("full-self.c", full_source)
        refused = self.build(source)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn(b"byte 1882 - unexpected token\r\n", refused.stderr)

    def test_full_profile_forward_definitions_and_local_recursion(self):
        source = self.source(
            "forward-recursive.c",
            b"static long descend(long); long later(long);"
            b"long later(long value){return value+3;}"
            b"long program_main(void){return later(descend(4));}"
            b"static long descend(long value){return value?descend(value-1)+1:0;}")
        built = self.build(source)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        evidence = Path(built.stdout.decode().strip())
        assembly = (evidence / "0.s").read_bytes()
        self.assertNotIn(b".extern descend\n", assembly)
        self.assertNotIn(b".extern later\n", assembly)
        self.assertEqual(assembly.count(b" call descend\n"), 2)
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000007\n"))

        conflicting_bytes = b"static long wrong(long);long wrong(long x){return x;}"
        conflicting = self.source("conflicting-forward.c", conflicting_bytes)
        refused = self.build(conflicting)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn(b"byte %d - conflicting linkage\r\n" %
                      conflicting_bytes.index(b"wrong", conflicting_bytes.index(b"wrong") + 1),
                      refused.stderr)

        missing_bytes = (b"static long absent(long);"
                         b"long program_main(void){return absent(1);}")
        missing = self.source("missing-static.c", missing_bytes)
        refused = self.build(missing)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn(b"byte %d - undefined static function\r\n" %
                      missing_bytes.index(b"absent"), refused.stderr)

    def test_full_profile_record_pointer_and_typed_static_array_lvalues(self):
        source = self.source(
            "record-lvalues.c",
            b"struct box{unsigned long value;unsigned mark;unsigned char flag;};"
            b"static struct box boxes[2]={0};"
            b"static unsigned long words[2]={0};"
            b"static unsigned marks[2]={0};"
            b"static unsigned char bytes[2]={0};"
            b"static unsigned bump(unsigned value){return value+1;}"
            b"long program_main(void){long a=0;long b=0;long c=0;long d=0;"
            b"long e=0;long f=0;long g=0;struct box *box=&boxes[0];"
            b"words[bump(0)]=bump(40);marks[bump(0)]=3;bytes[bump(0)]=2;"
            b"box->value=words[bump(0)]+bytes[bump(0)];"
            b"box->mark=marks[bump(0)];box->flag=bytes[bump(0)];"
            b"boxes[bump(0)].value=bump(10);boxes[bump(0)].mark=4;"
            b"boxes[bump(0)].flag=5;"
            b"return box->value+box->mark+box->flag+boxes[bump(0)].value+"
            b"boxes[bump(0)].mark+boxes[bump(0)].flag+a+b+c+d+e+f+g;}")
        built = self.build(source)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000044\n"))
        evidence = Path(built.stdout.decode().strip())
        assembly = (evidence / "0.s").read_bytes()
        self.assertGreaterEqual(assembly.count(b" shlq $3, %rax\n"), 2)
        self.assertGreaterEqual(assembly.count(b" shlq $2, %rax\n"), 2)
        self.assertGreaterEqual(assembly.count(b" shlq $4, %rax\n"), 6)
        self.assertIn(b" movq %rax, (%rcx)\n", assembly)
        self.assertIn(b" movl %eax, (%rcx)\n", assembly)
        self.assertIn(b" movb %al, (%rcx)\n", assembly)

        large = b"struct r0{unsigned long a,b,c,d;};"
        for level in range(1, 13):
            large += ("struct r%d{struct r%d a,b,c,d;}" % (level, level - 1)).encode()
            large += b";"
        large += (b"struct huge{unsigned long x;struct r12 a,b,c,d;};"
                  b"static long probe(struct huge *p){return p[1].x;}"
                  b"long program_main(void){return 0;}")
        large_source = self.source("large-record-scale.c", large)
        large_built = self.build(large_source)
        self.assertEqual(large_built.returncode, 0, large_built.stderr.decode())
        large_evidence = Path(large_built.stdout.decode().strip())
        large_assembly = (large_evidence / "0.s").read_bytes()
        self.assertIn(b" movq %rax, %rcx\n movq $-2147483640, %rax\n"
                      b" movl %eax, %eax\n imulq %rcx, %rax\n", large_assembly)

        invalid_bytes = (b"struct box{unsigned long value;};static struct box boxes[2]={0};"
                         b"long program_main(void){boxes[2].value=1;return 0;}")
        invalid = self.source("record-bound.c", invalid_bytes)
        refused = self.build(invalid)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn(b"byte %d - invalid array index\r\n" %
                      invalid_bytes.index(b"2].value"), refused.stderr)
        scalar_bytes = (b"static unsigned long words[2]={0};"
                        b"long program_main(void){words[2]=1;return 0;}")
        scalar = self.source("scalar-bound.c", scalar_bytes)
        refused = self.build(scalar)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn(b"byte %d - invalid array index\r\n" %
                      scalar_bytes.index(b"2]=1"), refused.stderr)
        rebuilt = self.build(source)
        self.assertEqual(rebuilt.returncode, 0, rebuilt.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000044\n"))

    def test_production_expression_parser_typed_ir_failures_bounds_and_retry(self):
        component_hashes = {
            "tokens": "afc3ac652cd0a43ab6d14c3cf9f48a5a95f183965241a7274c0677733d418a3d",
            "integers": "7a6460559fb51b76f6d7262ef434904d71617b9e65fbf126a2c9a2b3d211f1af",
            "nodes": "1411993ff6f94d2abf9222db7b7da902ec63d19d611b5c07ea2dfa6ddb50d3f5",
            "records": "e40c36ded5c1a0adccb5d078d2c4b2c4a77314aa57796bcec2c43d2a03648080",
            "locals": "f6a1246bfa72e79adef08937ce6e0c7ab71772414e0c3b542337b14ed78d892b",
            "storage": "c7d37c801834fa0fdc3ab0883a0c077456753c4f635573e8c9a35496025b9442",
            "enums": "b85f1206c55bddcc4878a58328a40f58b2198b03672e33ff1e1bc689bd2c1503",
            "parameters": "419e18e5f0ccc83ce545b10cb3870a9da436d0378c8d3885b0cf1ed7a66fd256",
            "parser": "7d12b3d60e894fd1f0dab72ac9cc44260264fc4d96d3898526e6ab5609c33800",
        }
        parser_file = (HERE / "full" / "parser.inc").read_bytes()
        self.assertEqual(EXPRESSION_PARSER,
                         parser_file[:parser_file.index(b"\nstatic void function")])
        self.assertIn(EXPRESSION_PARSER, EXPRESSION_SOURCE)
        self.assertEqual(set(EXTRACTED_COMPONENTS),
                         {"tokens", "integers", "nodes", "records", "locals",
                          "storage", "enums", "parameters", "parser"})
        for component, exact_bytes in EXTRACTED_COMPONENTS.items():
            with self.subTest(production_component=component):
                self.assertTrue(exact_bytes)
                self.assertEqual(hashlib.sha256(exact_bytes).hexdigest(),
                                 component_hashes[component])
                self.assertEqual(EXPRESSION_SOURCE.count(exact_bytes), 1)
        source = self.source("expression.c", EXPRESSION_SOURCE)

        def hosted(workspace=1048576, nodes=1024, objects=64, functions=64,
                   assembly=524288, diagnostic=65536):
            return ("--stream", "--workspace-limit", str(workspace),
                    "--assembly-limit", str(assembly),
                    "--diagnostic-limit", str(diagnostic),
                    "--node-limit", str(nodes), "--object-limit", str(objects),
                    "--function-limit", str(functions))

        built = self.build(source, options=hosted())
        self.assertEqual(built.returncode, 0, built.stderr.decode())

        def frames(*expressions):
            return b"".join(bytes((len(expression),)) + expression
                            for expression in expressions)

        def observations(data):
            answer = []
            offset = 0
            while offset < len(data):
                header = unpack_from("<4I", data, offset)
                offset += 16
                rows = [unpack_from("<6I", data, offset + i * 24)
                        for i in range(header[0])]
                offset += header[0] * 24
                answer.append((header, rows))
            self.assertEqual(offset, len(data))
            return answer

        original = b"flag ? twice(twice(words[1])) + box->value : 3u"
        changed = original.replace(b"words[1]", b"words[0]")
        status, output, diagnostic, result = self.run_program(frames(original, changed))
        self.assertEqual((status, diagnostic, result),
                         (0, b"", b"0000000000000000\n"))
        parsed = observations(output)
        expected = [
            (6, 1, 0, 1, 0, 0), (38, 42, 19, 336, 0, 0),
            (0, 7, 25, 1, 0, 0), (1, 10, 25, 3, 0, 0),
            (91, 42, 19, 2, 4, 8), (64, 10, 19, 5, 0, 0),
            (1, 8, 19, 6, 0, 0), (3, 8, 13, 7, 1, 0),
            (3, 8, 7, 8, 1, 0), (6, 43, 32, 2, 0, 0),
            (62, 10, 37, 10, 0, 0), (1, 10, 7, 9, 0, 0),
            (43, 10, 30, 12, 11, 0), (0, 8, 45, 3, 0, 0),
            (1, 10, 45, 14, 0, 0), (5, 10, 5, 1, 13, 15),
        ]
        self.assertEqual(parsed[0], ((16, 16, 10, 27), expected))
        changed_rows = list(expected)
        changed_rows[2] = (0, 7, 25, 0, 0, 0)
        self.assertEqual(parsed[1], ((16, 16, 10, 23), changed_rows))
        original_serialization = output[:16 + 16 * 24]

        unknown = b"sizeof(struct missing)"
        status, output, diagnostic, result = self.run_program(frames(unknown))
        self.assertEqual((status, output, result), (0, b"", b"0000000000000000\n"))
        self.assertEqual(diagnostic, (14).to_bytes(4, "little") + b"unknown tag\0")

        string_failure = b'"x" + )'
        status, output, diagnostic, result = self.run_program(frames(string_failure, original))
        self.assertEqual((status, result), (0, b"0000000000000000\n"))
        self.assertEqual(diagnostic,
                         (6).to_bytes(4, "little") + b"expected identifier\0")
        self.assertEqual(output, original_serialization)

        malformed = b"1 + )"
        fit = b"(" * 23 + b"1" + b")" * 23
        over = b"(" * 24 + b"1" + b")" * 24
        retry = b"flag ? 1u : 2u"
        status, output, diagnostic, result = self.run_program(
            frames(malformed, over, fit, retry))
        self.assertEqual((status, result), (0, b"0000000000000000\n"))
        self.assertEqual(diagnostic,
                         (4).to_bytes(4, "little") + b"expected identifier\0" +
                         (24).to_bytes(4, "little") + b"nesting limit\0")
        retried = observations(output)
        self.assertEqual(retried[0][0][3], 1)
        self.assertEqual(retried[1][0][3], 1)

        evidence = Path(built.stdout.decode().strip())
        report = json.loads((evidence / "report.json").read_text())
        requirements = report["translations"][0]["requirements"]
        exact_workspace = requirements["workspace_bytes"]
        exact_nodes = requirements["peak_nodes"] + 1
        exact_objects = requirements["objects"]
        exact_assembly = requirements["assembly_bytes"]
        exact_log = (evidence / "0.cc.log").stat().st_size
        self.assertEqual((requirements["source_bytes"], exact_workspace, exact_nodes,
                          exact_objects, requirements["functions"]),
                         (len(EXPRESSION_SOURCE), 264332, 749, 63, 60))
        self.assertIn(b"function expression expression=unsigned frame=496 ",
                      (evidence / "0.cc.log").read_bytes())
        assembly = (evidence / "0.s").read_bytes()
        def frame(name):
            match = re.search(rb"(?m)^" + name +
                              rb":\n pushq %rbp\n movq %rsp, %rbp\n subq \$(\d+), %rsp\n",
                              assembly)
            self.assertIsNotNone(match)
            return 16 + int(match.group(1))
        parser_stack = (frame(b"stream_main") + frame(b"parse_one") +
                        24 * (frame(b"expression") + frame(b"atom")) +
                        frame(b"next") + frame(b"trivia"))
        self.assertEqual(parser_stack, 30352)

        exact = hosted(exact_workspace, exact_nodes, exact_objects, 64,
                       exact_assembly, exact_log)
        fitted = self.build(source, options=exact)
        self.assertEqual(fitted.returncode, 0, fitted.stderr.decode())
        fitted_image = self.exe.read_bytes()
        for label, options, why in (
                ("workspace", hosted(exact_workspace - 1, exact_nodes, exact_objects, 64,
                                     exact_assembly, exact_log), b"workspace full"),
                ("nodes", hosted(exact_workspace, exact_nodes - 1, exact_objects, 64,
                                 exact_assembly, exact_log), b"IR limit"),
                ("objects", hosted(exact_workspace, exact_nodes, exact_objects - 1, 64,
                                   exact_assembly, exact_log), b"object limit"),
                ("functions", hosted(exact_workspace, exact_nodes, exact_objects, 63,
                                     exact_assembly, exact_log), b"function limit"),
                ("assembly", hosted(exact_workspace, exact_nodes, exact_objects, 64,
                                    exact_assembly - 1, exact_log), b"output full")):
            with self.subTest(capacity=label):
                refused = self.build(source, options=options)
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn(why, refused.stderr)
                self.assertEqual(self.exe.read_bytes(), fitted_image)

        refused = self.build(source, options=hosted(
            exact_workspace, exact_nodes, exact_objects, 64, exact_assembly, exact_log - 1))
        self.assertNotEqual(refused.returncode, 0)
        self.assertEqual(self.exe.read_bytes(), fitted_image)
        rebuilt = self.build(source, options=exact)
        self.assertEqual(rebuilt.returncode, 0, rebuilt.stderr.decode())
        self.assertEqual(self.exe.read_bytes(), fitted_image)

    def test_production_scanner_tokens_locations_failures_and_retry(self):
        tokens = (HERE / "full" / "tokens.inc").read_bytes()
        for name in (b"peek", b"trivia", b"letter", b"digit", b"decimal_digits",
                     b"hexadecimal", b"next", b"word"):
            self.assertIn(name + b"(", SCANNER)
        self.assertIn(SCANNER, SCANNER_SOURCE)
        source = self.source("scanner.c", SCANNER_SOURCE)
        def hosted(workspace=1048576, nodes=1024, objects=32,
                   assembly=524288, diagnostic=65536):
            return ("--stream", "--workspace-limit", str(workspace),
                    "--assembly-limit", str(assembly),
                    "--diagnostic-limit", str(diagnostic),
                    "--node-limit", str(nodes), "--object-limit", str(objects))

        built = self.build(source, options=hosted())
        self.assertEqual(built.returncode, 0, built.stderr.decode())

        def word(value):
            return int(value).to_bytes(4, "little")

        sample = b"alpha9 4294967295u<=beta&&7\r\n/*mix\ncomment*/x>>2//tail\r+y"
        kinds = {"END": 0, "NAME": 1, "NUMBER": 2, "LE": 188,
                 "AND": 166, "SHR": 130}
        expected = bytearray()
        for kind, begin, end, value, scalar, head in (
                (kinds["NAME"], 0, 6, 0, 0, 1),
                (kinds["NUMBER"], 7, 18, 4294967295, 8, 0),
                (kinds["LE"], 18, 20, 0, 0, 0),
                (kinds["NAME"], 20, 24, 0, 0, 0),
                (kinds["AND"], 24, 26, 0, 0, 0),
                (kinds["NUMBER"], 26, 27, 7, 7, 0),
                (kinds["NAME"], 44, 45, 0, 0, 1),
                (kinds["SHR"], 45, 47, 0, 0, 0),
                (kinds["NUMBER"], 47, 48, 2, 7, 0),
                (43, 55, 56, 0, 0, 1),
                (kinds["NAME"], 56, 57, 0, 0, 0),
                (kinds["END"], 57, 57, 0, 0, 0)):
            expected += b"".join(map(word, (kind, begin, end, value, scalar, head)))
        data = bytes((len(sample),)) + sample
        self.assertEqual(self.run_program(data),
                         (0, bytes(expected), b"", b"0000000000000000\n"))

        changed = b"a==1 a!=2"
        changed_output = bytearray()
        for kind, begin, end, value, scalar, head in (
                (1, 0, 1, 0, 0, 1), (189, 1, 3, 0, 0, 0), (2, 3, 4, 1, 7, 0),
                (1, 5, 6, 0, 0, 0), (161, 6, 8, 0, 0, 0), (2, 8, 9, 2, 7, 0),
                (0, 9, 9, 0, 0, 0)):
            changed_output += b"".join(map(word, (kind, begin, end, value, scalar, head)))
        self.assertEqual(self.run_program(bytes((len(changed),)) + changed),
                         (0, bytes(changed_output), b"", b"0000000000000000\n"))

        comments = (b"a/*x\n*/#", b"a/*x\r\n*/#", b"a/*x\r*/#")
        comment_data = b"".join(bytes((len(frame),)) + frame for frame in comments)
        comment_output = bytearray()
        for frame in comments:
            begin = frame.index(b"#")
            for record in ((1, 0, 1, 0, 0, 1),
                           (35, begin, begin + 1, 0, 0, 1),
                           (0, begin + 1, begin + 1, 0, 0, 0)):
                comment_output += b"".join(map(word, record))
        self.assertEqual(self.run_program(comment_data),
                         (0, bytes(comment_output), b"", b"0000000000000000\n"))

        overflow = b"4294967296"
        comment = b"/* broken"
        retry = b"retry"
        data = (bytes((len(overflow),)) + overflow + bytes((len(comment),)) + comment
                + bytes((len(retry),)) + retry)
        retry_output = b"".join(map(word, (1, 0, 5, 0, 0, 1, 0, 5, 5, 0, 0, 0)))
        diagnostic = word(0) + b"literal overflow\0" + word(0) + b"unterminated comment\0"
        self.assertEqual(self.run_program(data),
                         (0, retry_output, diagnostic, b"0000000000000000\n"))

        evidence = Path(built.stdout.decode().strip())
        report = json.loads((evidence / "report.json").read_text())
        self.assertEqual((evidence / "0.source").read_bytes(), SCANNER_SOURCE)
        requirements = report["translations"][0]["requirements"]
        self.assertEqual(requirements["source_bytes"], len(SCANNER_SOURCE))
        self.assertEqual(requirements["assembly_bytes"], (evidence / "0.s").stat().st_size)
        self.assertEqual(requirements["workspace_bytes"],
                         requirements["source_bytes"] + requirements["assembly_bytes"])
        self.assertGreater(requirements["peak_nodes"], 127)
        self.assertGreater(requirements["objects"], 16)
        self.assertLess(requirements["peak_nodes"], 1024)
        self.assertLessEqual(requirements["objects"], 32)
        self.assertGreater((evidence / "0.o").stat().st_size, 0)

        exact_workspace = requirements["workspace_bytes"]
        exact_nodes = requirements["peak_nodes"] + 1
        exact_objects = requirements["objects"]
        exact_assembly = requirements["assembly_bytes"]
        exact_log = (evidence / "0.cc.log").stat().st_size
        exact = hosted(exact_workspace, exact_nodes, exact_objects,
                       exact_assembly, exact_log)
        fitted = self.build(source, options=exact)
        self.assertEqual(fitted.returncode, 0, fitted.stderr.decode())
        fitted_evidence = Path(fitted.stdout.decode().strip())
        fitted_assembly = (fitted_evidence / "0.s").read_bytes()
        fitted_log = (fitted_evidence / "0.cc.log").read_bytes()
        fitted_image = self.exe.read_bytes()

        for label, options, why in (
                ("workspace", hosted(exact_workspace - 1, exact_nodes, exact_objects,
                                     exact_assembly, exact_log), b"workspace full"),
                ("nodes", hosted(exact_workspace, exact_nodes - 1, exact_objects,
                                 exact_assembly, exact_log), b"IR limit"),
                ("objects", hosted(exact_workspace, exact_nodes, exact_objects - 1,
                                   exact_assembly, exact_log), b"object limit")):
            with self.subTest(capacity=label):
                refused = self.build(source, options=options)
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn(why, refused.stderr)
                failed = Path(refused.stdout.decode().strip())
                self.assertEqual((failed / "0.s").read_bytes(), b"")
                self.assertEqual(self.exe.read_bytes(), fitted_image)

        refused = self.build(source, options=hosted(
            exact_workspace, exact_nodes, exact_objects, exact_assembly - 1, exact_log))
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn(b"output full", refused.stderr)
        failed = Path(refused.stdout.decode().strip())
        self.assertEqual((failed / "0.s").read_bytes(), fitted_assembly[:-1])
        self.assertEqual(self.exe.read_bytes(), fitted_image)

        refused = self.build(source, options=hosted(
            exact_workspace, exact_nodes, exact_objects, exact_assembly, exact_log - 1))
        self.assertNotEqual(refused.returncode, 0)
        failed = Path(refused.stdout.decode().strip())
        self.assertEqual((failed / "0.s").read_bytes(), fitted_assembly)
        self.assertEqual((failed / "0.cc.log").read_bytes(), fitted_log[:-1])
        self.assertEqual(self.exe.read_bytes(), fitted_image)

        retried = self.build(source, options=exact)
        self.assertEqual(retried.returncode, 0, retried.stderr.decode())
        self.assertEqual(self.exe.read_bytes(), fitted_image)

    def test_full_profile_include_after_multiline_block_comment(self):
        header = b"typedef long result;"

        def supplied(ending):
            main = (b"typedef long prior;/*x" + ending + b"*/#include \"h\"" + ending +
                    b"result program_main(void){return 7;}")
            return main + b"\x1eH\nh\n" + header + b"\x1e"

        images = []
        for name, ending in (("lf", b"\n"), ("crlf", b"\r\n"), ("cr", b"\r")):
            with self.subTest(ending=name):
                source = self.source("block-" + name + ".c", supplied(ending))
                built = self.build(source)
                self.assertEqual(built.returncode, 0, built.stderr.decode())
                self.assertEqual(self.run_program(),
                                 (0, b"", b"", b"0000000000000007\n"))
                images.append(self.exe.read_bytes())

        retry = self.source("block-retry.c", supplied(b"\n"))
        built = self.build(retry)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.exe.read_bytes(), images[0])

    def test_full_profile_nested_control_scope_bound_and_retry(self):
        nested = self.source(
            "nested.c",
            b"long program_main(void){long outer=2;long total=0;"
            b"while(outer){long inner=3;while(inner){inner=inner-1;"
            b"if(inner==1)continue;total+=outer;}outer=outer-1;}"
            b"if(total==6){long scoped=1;}long scoped=7;return scoped;}")
        built = self.build(nested)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000007\n"))

        def controls(count):
            return (b"long program_main(void){" + b"if(1){" * count + b"return 7;" +
                    b"}" * count + b"return 0;}")

        fit_bytes = controls(16)
        fit = self.source("control-fit.c", fit_bytes)
        built = self.build(fit)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000007\n"))
        saved = self.exe.read_bytes()

        over_bytes = controls(17)
        over = self.source("control-over.c", over_bytes)
        refused = self.build(over)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn(b"byte %d - control nesting limit\r\n" % over_bytes.rindex(b"if(1)"),
                      refused.stderr)
        self.assertEqual(self.exe.read_bytes(), saved)

        retried = self.build(fit)
        self.assertEqual(retried.returncode, 0, retried.stderr.decode())
        self.assertEqual(self.exe.read_bytes(), saved)

    def test_full_profile_local_and_static_bss_bounds_and_retry(self):
        local_fit = self.source(
            "local-fit.c",
            b"long program_main(void){long a=1;long b=2;long c=3;long d=4;"
            b"long e=5;long f=6;long g=7;long h=8;return h;}")
        built = self.build(local_fit)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000008\n"))
        saved = self.exe.read_bytes()

        local_over_bytes = (
            b"long program_main(void){long a=1;long b=2;long c=3;long d=4;"
            b"long e=5;long f=6;long g=7;long h=8;long i=9;return i;}")
        local_over = self.source("local-over.c", local_over_bytes)
        refused = self.build(local_over)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn(b"byte %d - local limit\r\n" % local_over_bytes.index(b"i=9"),
                      refused.stderr)
        self.assertEqual(self.exe.read_bytes(), saved)

        bss_fit = self.source(
            "bss-fit.c",
            b"typedef unsigned char uint8_t;static uint8_t bytes[786432];"
            b"long program_main(void){return !&bytes[786431];}")
        built = self.build(bss_fit)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000000\n"))
        saved = self.exe.read_bytes()

        bss_over_bytes = (
            b"typedef unsigned char uint8_t;static uint8_t bytes[786433];"
            b"long program_main(void){return 0;}")
        bss_over = self.source("bss-over.c", bss_over_bytes)
        refused = self.build(bss_over)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn(b"byte %d - storage limit\r\n" % bss_over_bytes.index(b"bytes"),
                      refused.stderr)
        self.assertEqual(self.exe.read_bytes(), saved)

        retried = self.build(bss_fit)
        self.assertEqual(retried.returncode, 0, retried.stderr.decode())
        self.assertEqual(self.exe.read_bytes(), saved)

    def test_character_literal_failure_keeps_program_and_clean_retry(self):
        saved = self.source("saved.c", b"long program_main(void) { return 7; }\n")
        built = self.build(saved)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        original = self.exe.read_bytes()

        malformed_bytes = b"long program_main(void) { return 'ab'; }\n"
        malformed = self.source("malformed-character.c", malformed_bytes)
        refused = self.build(malformed)
        self.assertNotEqual(refused.returncode, 0)
        mark = malformed_bytes.index(b"'ab'")
        self.assertIn(f"byte {mark} - malformed character literal\r\n".encode(), refused.stderr)
        self.assertEqual(self.exe.read_bytes(), original)
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000007\n"))

        corrected = self.source("character.c", b"long program_main(void) { return 'A'; }\n")
        rebuilt = self.build(corrected)
        self.assertEqual(rebuilt.returncode, 0, rebuilt.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000041\n"))

    def test_production_scanner_predicates_classify_every_byte(self):
        source = self.source("predicates.c", b"long read_byte(void);\n" + scanner_predicates() +
                             b"long stream_main(void) {\n"
                             b"unsigned c = read_byte();\n"
                             b"return letter(c) + 2 * digit(c);\n}\n")
        built = self.build(source, options=("--stream",))
        self.assertEqual(built.returncode, 0, built.stderr.decode())

        letters = b"ABCDEFGHIJKLMNOPQRSTUVWXYZ_abcdefghijklmnopqrstuvwxyz"
        digits = b"0123456789"
        for byte in range(256):
            with self.subTest(byte=byte):
                expected = (1 if byte in letters else 0) + (2 if byte in digits else 0)
                self.assertEqual(self.run_program(bytes((byte,))),
                                 (0, b"", b"", f"{expected:016x}\n".encode()))

    def test_signed_and_unsigned_relations_have_distinct_true_and_false_results(self):
        source = self.source(
            "relations.c",
            b"static long signed_relations(long low, long high) {\n"
            b"return (low < high) + 2 * (high < low)\n"
            b"+ 4 * (low <= high) + 8 * (high <= low)\n"
            b"+ 16 * (high > low) + 32 * (low > high)\n"
            b"+ 64 * (high >= low) + 128 * (low >= high)\n"
            b"+ 256 * (low == low) + 512 * (low == high);\n}\n"
            b"static long unsigned_relations(unsigned low, unsigned high) {\n"
            b"return (low < high) + 2 * (high < low)\n"
            b"+ 4 * (low <= high) + 8 * (high <= low)\n"
            b"+ 16 * (high > low) + 32 * (low > high)\n"
            b"+ 64 * (high >= low) + 128 * (low >= high)\n"
            b"+ 256 * (low == low) + 512 * (low == high);\n}\n"
            b"long program_main(void) {\n"
            b"return signed_relations(-2, 1)\n"
            b"+ 1024 * unsigned_relations(1, 4294967295);\n}\n")
        built = self.build(source)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000055555\n"))

    def test_logical_operators_short_circuit_and_test_the_full_word(self):
        source = self.source(
            "short-circuit.c",
            b"void write_byte(long);\n"
            b"static unsigned long wide(unsigned long x) { return x + 1; }\n"
            b"static unsigned long visit(long mark, unsigned long value) {\n"
            b"write_byte(mark);\nreturn value;\n}\n"
            b"long stream_main(void) {\n"
            b"return (0 && visit('A', wide(4294967295)))\n"
            b"+ (1 || visit('B', wide(4294967295)))\n"
            b"+ (1 && visit('C', wide(4294967295))) * 2\n"
            b"+ (0 || visit('D', wide(4294967295))) * 4\n"
            b"+ (1 || 0 && visit('E', wide(4294967295))) * 8\n"
            b"+ (0 || 1 && visit('F', wide(4294967295))) * 16;\n}\n")
        built = self.build(source, options=("--stream",))
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"CDF", b"", b"000000000000001f\n"))
    def test_compiler_output_helpers_emit_exact_separate_streams_and_recover(self):
        program = SOURCE
        source = self.source("output.c", program)
        built = self.build(source, options=("--stream",))
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        expected = (0, b'[line\nquote=" slash=\\stop]',
                    b"diagnostic\tstream\r\n", b"0000000000000000\n")
        self.assertEqual(self.run_program(), expected)
        original = self.exe.read_bytes()
        evidence = Path(built.stdout.decode().strip())
        assembly = (evidence / "0.s").read_bytes()
        self.assertEqual(assembly.count(b".extern write_byte\n"), 1)
        self.assertEqual(assembly.count(b".extern write_log_byte\n"), 1)
        self.assertEqual(assembly.count(b" leaq .L"), 4)
        self.assertEqual(assembly.count(b".section .rdata\n"), 1)
        compiler_log = (evidence / "0.cc.log").read_bytes()
        for name in (b"put", b"text", b"emit", b"report"):
            self.assertRegex(compiler_log, rb"function " + name +
                             rb" expression=void frame=\d+ result=none ")
        adapted = (evidence / "0.elf.s").read_bytes()
        self.assertNotIn(b".section .rdata\n", adapted)
        self.assertEqual(adapted.count(b".section .rodata\n"), 1)

        bad_program = (b"#pragma megados role program\n" + INTERFACE
                       + b"long stream_main(void) { text(1, false); return 0; }\n")
        bad = self.source("bad-pointer.c", bad_program)
        refused = self.build(bad, options=("--stream",))
        self.assertNotEqual(refused.returncode, 0)
        at = bad_program.index(b"1, false")
        diagnostic = f"byte {at} - incompatible pointer\r\n".encode()
        self.assertIn(diagnostic, refused.stderr)
        failed = Path(refused.stdout.decode().strip())
        self.assertEqual((failed / "0.s").read_bytes(), b"")
        self.assertEqual((failed / "0.cc.log").read_bytes(), diagnostic)
        self.assertEqual(self.exe.read_bytes(), original)
        self.assertEqual(self.run_program(), expected)

        refused = self.build(source, options=("--stream", "--assembly-limit",
                                              str(len(assembly) - 1)))
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn(b"output full\r\n", refused.stderr)
        failed = Path(refused.stdout.decode().strip())
        partial = failed / "0.s"
        self.assertEqual(partial.read_bytes(), assembly[:-1])
        self.assertEqual((failed / "0.cc.log").read_bytes(),
                         f"byte {len(program)} - output full\r\n".encode())
        self.assertEqual(assembly[-1:], b"\n")
        self.assertEqual(self.exe.read_bytes(), original)
        self.assertEqual(self.run_program(), expected)

        rebuilt = self.build(source, options=("--stream", "--assembly-limit", str(len(assembly))))
        self.assertEqual(rebuilt.returncode, 0, rebuilt.stderr.decode())
        clean = Path(rebuilt.stdout.decode().strip())
        self.assertEqual((clean / "0.s").read_bytes(), assembly)
        self.assertEqual(self.run_program(), expected)

    def test_link_separately_translated_caller_and_edited_helper(self):
        role = b"#pragma megados role program\n"
        caller = self.source("caller.c", role + b"long helper(long);\n"
                             b"long program_main(void) { return 1 + helper(40); }\n")
        for source, answer in ((b"x + 1", b"000000000000002a\n"),
                               (b"x + 2", b"000000000000002b\n")):
            with self.subTest(helper=source):
                helper = self.source("helper.c", role + b"long helper(long x) { return " +
                                     source + b"; }\n")
                built = self.build(caller, helper)
                self.assertEqual(built.returncode, 0, built.stderr.decode())
                self.assertEqual(self.run_program(), (0, b"", b"", answer))

    def test_compiler_record_offset_alignment_expressions(self):
        caller = self.source(
            "alignment.c",
            b"unsigned compiler_padded(unsigned, unsigned);\n"
            b"unsigned long widen(unsigned x) { return x; }\n"
            b"long program_main(void) {\n"
            b"if (compiler_padded(4294967288u, 8) - 4294967288u) return 0;\n"
            b"if (compiler_padded(4294967289u, 8)) return 0;\n"
            # At a multiple of ten, unchecked wrap would give four, not zero.
            b"if (compiler_padded(4294967295u, 10)) return 0;\n"
            b"return widen(compiler_padded(0x80000000u, 8))\n"
            b"+ compiler_padded(0, 8) + compiler_padded(1, 8)\n"
            b"+ compiler_padded(7, 8) + compiler_padded(8, 8)\n"
            b"+ compiler_padded(9, 8);\n}\n",
        )
        built = self.build(caller, HERE / "arithmetic.c")
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000080000028\n"))
        evidence = Path(built.stdout.decode().strip())
        assembly = (evidence / "1.s").read_bytes()
        log = (evidence / "1.cc.log").read_bytes()
        self.assertIn(b" movq $0, %rdx\n divl %ecx\n movl %edx, %eax\n", assembly)
        self.assertNotIn(b"__udiv", assembly)
        self.assertIn(b"function compiler_padded expression=unsigned", log)
        self.assertIn(b"argument=INTEGER,INTEGER helpers=0", log)

    def test_compiler_decimal_limit_diagnostics_and_retry(self):
        maximum = self.source(
            "maximum.c",
            b"unsigned compiler_literal_overflow(unsigned, unsigned);\n"
            b"long program_main(void) {\n"
            b"if (compiler_literal_overflow(429496729u, 5)) return 0;\n"
            b"return compiler_literal_overflow(429496729u, 6) ? 4294967295u : 0;\n}\n",
        )
        built = self.build(maximum, HERE / "arithmetic.c")
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"00000000ffffffff\n"))
        evidence = Path(built.stdout.decode().strip())
        assembly = (evidence / "1.s").read_bytes()
        log = (evidence / "1.cc.log").read_bytes()
        self.assertIn(b" movq $0, %rdx\n divl %ecx\n", assembly)
        self.assertIn(b" seta %al\n", assembly)
        self.assertNotIn(b"__udiv", assembly)
        self.assertIn(b"function compiler_literal_overflow expression=int", log)
        self.assertIn(b"argument=INTEGER,INTEGER helpers=0", log)
        saved = self.exe.read_bytes()

        malformed_data = b"long program_main(void) { return 4294967295u / ; }\n"
        malformed = self.source("malformed-arithmetic.c", malformed_data)
        refused = self.build(malformed)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn(b"byte %d - expected identifier\r\n" % malformed_data.index(b";"),
                      refused.stderr)
        self.assertEqual(self.exe.read_bytes(), saved)
        self.assertEqual(self.run_program(), (0, b"", b"", b"00000000ffffffff\n"))

        overflow_data = b"long program_main(void) { return 4294967296u; }\n"
        overflow = self.source("overflow.c", overflow_data)
        refused = self.build(overflow)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn(b"byte %d - literal overflow\r\n" % overflow_data.index(b"4294967296"),
                      refused.stderr)
        self.assertEqual(self.exe.read_bytes(), saved)

        retried = self.build(maximum, HERE / "arithmetic.c")
        self.assertEqual(retried.returncode, 0, retried.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"00000000ffffffff\n"))

    def test_unsigned_right_shift_keeps_the_left_operand_width(self):
        caller = self.source(
            "shift.c",
            b"unsigned long high(unsigned long x) { return x << 63; }\n"
            b"long program_main(void) {\n"
            b"return (0x80000000u >> 31) + 10 * (high(1) >> 63);\n}\n",
        )
        built = self.build(caller)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"000000000000000b\n"))

    def test_compiler_packed_parameter_type_expressions(self):
        # Signature bytes are 1, 2, 5, 8 and 10 from low to high. Four
        # eight-bit place advances put the independently known fifth type
        # above the decimal low word 0x08050201 (134545921).
        caller = self.source(
            "packed-types.c",
            b"unsigned long compiler_advance_type_place(unsigned long);\n"
            b"unsigned long compiler_drop_type(unsigned long);\n"
            b"unsigned compiler_first_type(unsigned long);\n"
            b"static unsigned long packed(void) {\n"
            b"unsigned long place = 1;\n"
            b"place = compiler_advance_type_place(place);\n"
            b"place = compiler_advance_type_place(place);\n"
            b"place = compiler_advance_type_place(place);\n"
            b"place = compiler_advance_type_place(place);\n"
            b"return 10 * place + 134545921u;\n}\n"
            b"long program_main(void) {\n"
            b"unsigned long types = packed();\n"
            b"unsigned long third = compiler_drop_type(compiler_drop_type(types));\n"
            b"unsigned long fifth = compiler_drop_type(compiler_drop_type(third));\n"
            b"return compiler_first_type(types) + 100 * compiler_first_type(third)\n"
            b"+ 10000 * compiler_first_type(fifth);\n}\n",
        )
        built = self.build(caller, HERE / "arithmetic.c")
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000018895\n"))
        evidence = Path(built.stdout.decode().strip())
        assembly = (evidence / "1.s").read_bytes()
        log = (evidence / "1.cc.log").read_bytes()
        self.assertIn(b" shlq %cl, %rax\n", assembly)
        self.assertIn(b" shrq %cl, %rax\n", assembly)
        self.assertIn(b" andq %rcx, %rax\n", assembly)
        self.assertNotIn(b".extern", assembly)
        self.assertIn(b"argument=INTEGER helpers=0", log)

    def test_program_definitions_cannot_interpose_on_the_runtime(self):
        entry = self.source("entry.c", b"long dprintf(void) { return 17; }\n"
                            b"long program_main(void) { return dprintf(); }\n")
        writer = self.source("writer.c", b"long write(void) { return 1; }\n")
        for files, options, data, expected in (
            ((entry,), (), b"", (0, b"", b"", b"0000000000000011\n")),
            ((HERE / "filter.c", HERE / "transform.c", writer), ("--stream",),
             b"\x00\xff", (0, b"\x01\x00", b"", b"0000000000000000\n")),
        ):
            with self.subTest(sources=files):
                built = self.build(*files, options=options)
                self.assertEqual(built.returncode, 0, built.stderr.decode())
                self.assertEqual(self.run_program(data), expected)

    def test_reject_output_aliases_before_building(self):
        original = b"long program_main(void) { return 7; }\n"
        for kind in ("same path", "symlink", "hardlink", "missing parents"):
            with self.subTest(kind=kind):
                source = self.source("input.c", original)
                output = self.work / kind
                if kind == "same path":
                    output = source
                elif kind == "symlink":
                    output.symlink_to(source)
                elif kind == "hardlink":
                    os.link(source, output)
                else:
                    output = self.work / "newdir" / "child" / ".." / ".." / source.name
                    self.assertFalse(output.parent.exists())
                refused = self.build(source, output=output)
                self.assertEqual(source.read_bytes(), original)
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn(b"output aliases input source", refused.stderr)
                self.assertEqual(refused.stdout, b"")
                self.assertEqual(list(self.work.glob(f".{output.name}.*")), [])
                self.assertTrue(output.samefile(source))

    def test_parent_symlink_and_dot_dot_share_one_destination(self):
        actual_parent = self.work.resolve() / "other"
        target = actual_parent / "sub"
        target.mkdir(parents=True)
        link = self.work / "link"
        link.symlink_to(target, target_is_directory=True)
        output = link / ".." / "program"
        self.exe = actual_parent / "program"

        built = self.build(HERE / "witness.c", output=output)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        evidence = Path(built.stdout.decode().strip())
        self.assertEqual(evidence.parent, actual_parent)
        report = json.loads((evidence / "report.json").read_text())
        self.assertEqual(report["output"], str(self.exe))
        self.assertEqual(report["stages"][-1]["destination"], str(self.exe))
        self.assertTrue(output.samefile(self.exe))
        self.assertFalse((self.work / "program").exists())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000100000001\n"))

    def test_publication_keeps_executable_permissions_and_clears_special_bits(self):
        source = self.source("new.c", b"long program_main(void) { return 7; }\n")
        for old_mode in (0o600, 0o6751):
            with self.subTest(old_mode=oct(old_mode)):
                self.exe.write_bytes(b"placeholder")
                self.exe.chmod(old_mode)
                built = self.build(source)
                self.assertEqual(built.returncode, 0, built.stderr.decode())
                mode = stat.S_IMODE(self.exe.stat().st_mode)
                self.assertEqual(mode & 0o7000, 0)
                if old_mode & 0o111:
                    self.assertEqual(mode, 0o751)
                else:
                    self.assertTrue(mode & 0o111)
                self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000007\n"))

    def test_require_one_selected_entry_without_arguments(self):
        parameterized = self.source("parameterized.c", b"long stream_main(long x) { return x; }\n")
        missing = self.source("missing.c", b"long helper(void) { return 7; }\n")
        first = self.source("first.c", b"long stream_main(void) { return 1; }\n")
        second = self.source("second.c", b"long stream_main(void) { return 2; }\n")
        for files in ((parameterized,), (missing,), (first, second)):
            with self.subTest(sources=files):
                refused = self.build(*files, options=("--stream",))
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn(b"expected exactly one no-argument entry: stream_main", refused.stderr)
                self.assertFalse(self.exe.exists())
                evidence = Path(refused.stdout.decode().strip())
                report = json.loads((evidence / "report.json").read_text())
                self.assertNotIn("link", [stage["stage"] for stage in report["stages"]])

        built = self.build(first, options=("--stream",))
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000001\n"))

    def test_publish_rejections_record_the_candidate_and_keep_the_saved_image(self):
        built = self.build(HERE / "witness.c")
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        original = self.exe.read_bytes()
        edited = self.source("corrected.c", b"long program_main(void) { return 7; }\n")
        destination_dir = self.work / "directory"
        destination_dir.mkdir()
        destination_link = self.work / "symlink"
        destination_link.symlink_to(self.exe)

        candidates = []
        for destination in (destination_dir, destination_link):
            with self.subTest(destination=destination.name):
                refused = self.build(edited, output=destination)
                self.assertNotEqual(refused.returncode, 0)
                evidence = Path(refused.stdout.decode().strip())
                report = json.loads((evidence / "report.json").read_text())
                self.assertIn("output is not a regular file", report["error"] or "")
                stage = report["stages"][-1]
                self.assertEqual((stage["stage"], stage["returncode"]), ("publish", 1))
                self.assertEqual(stage["destination"], str(destination))
                self.assertGreater(stage["elapsed_ns"], 0)
                candidate = (evidence / "image").read_bytes()
                candidates.append(candidate)
                self.assertEqual(report["artifacts"]["image"],
                                 {"bytes": len(candidate), "sha256": hashlib.sha256(candidate).hexdigest()})
                self.assertNotIn("report.json", report["artifacts"])
                self.assertEqual(self.exe.read_bytes(), original)
                self.assertEqual(self.run_program(), (0, b"", b"", b"0000000100000001\n"))

        self.assertTrue(destination_dir.is_dir())
        self.assertTrue(destination_link.is_symlink())
        rebuilt = self.build(edited)
        self.assertEqual(rebuilt.returncode, 0, rebuilt.stderr.decode())
        self.assertEqual(candidates, [self.exe.read_bytes()] * 2)
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000007\n"))

    def test_failed_builds_keep_the_prior_image_and_mode_until_retry(self):
        built = self.build(HERE / "witness.c")
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.exe.chmod(0o751)
        original = self.exe.read_bytes()
        malformed = self.source("malformed.c", b"long program_main(void) { return ; }\n")
        unresolved = self.source("unresolved.c", b"long absent(void);\n"
                                 b"long program_main(void) { return absent(); }\n")
        edited = self.source("corrected.c", b"long program_main(void) { return 7; }\n")

        for src, options, diagnostic, size in (
            (malformed, (), b"byte 33 - expected identifier\r\n", 0),
            (unresolved, (), b"undefined reference to", None),
            (edited, ("--assembly-limit", "8"), b"output full\r\n", 8),
        ):
            with self.subTest(source=src.name):
                refused = self.build(src, options=options)
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn(diagnostic, refused.stderr)
                evidence = Path(refused.stdout.decode().strip())
                if size is not None:
                    self.assertEqual((evidence / "0.s").stat().st_size, size)
                self.assertEqual(self.exe.read_bytes(), original)
                self.assertEqual(stat.S_IMODE(self.exe.stat().st_mode), 0o751)
                self.assertEqual(self.run_program(), (0, b"", b"", b"0000000100000001\n"))

        rebuilt = self.build(edited)
        self.assertEqual(rebuilt.returncode, 0, rebuilt.stderr.decode())
        self.assertEqual(stat.S_IMODE(self.exe.stat().st_mode), 0o751)
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000007\n"))

    def test_counted_filter_bytes_and_result_use_separate_streams(self):
        original = HERE / "transform.c"
        updated = self.source("transform.c", original.read_bytes().replace(b"byte + 1", b"byte + 2"))
        data = b"\x00\xfe\xff\x01\x00\r\n"
        for helper, expected in ((original, b"\x01\xff\x00\x02\x01\x0e\x0b"),
                                 (updated, b"\x02\x00\x01\x03\x02\x0f\x0c")):
            with self.subTest(expected=expected):
                built = self.build(HERE / "filter.c", helper, options=("--stream",))
                self.assertEqual(built.returncode, 0, built.stderr.decode())
                self.assertEqual(self.run_program(data), (0, expected, b"", b"0000000000000000\n"))
                self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000000\n"))

        reader, writer = os.pipe()
        os.close(reader)
        with os.fdopen(writer, "wb") as closed_pipe:
            self.assertEqual(self.run_program(data, output=closed_pipe),
                             (0, None, b"", b"0000000000000002\n"))

    def test_stream_grants_require_the_correct_descriptor_direction(self):
        source = self.source("grants.c", b"long have_input(void);\nlong have_output(void);\n"
                             b"long have_log(void);\nlong stream_main(void) {\n"
                             b"return have_input() + 2 * have_output() + 4 * have_log();\n}\n")
        built = self.build(source, options=("--stream",))
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000007\n"))
        path = self.work / "redirected"
        with path.open("wb") as write_only, path.open("rb") as read_only:
            for redirect, answer in (
                ({"input_stream": write_only}, b"0000000000000006\n"),
                ({"output": read_only}, b"0000000000000005\n"),
                ({"diagnostics": read_only}, b"0000000000000003\n"),
            ):
                with self.subTest(redirect=list(redirect)):
                    status, _, _, result = self.run_program(**redirect)
                    self.assertEqual((status, result), (0, answer))

        path_only = os.open(path, os.O_PATH)
        try:
            status, _, _, result = self.run_program(input_stream=path_only)
            self.assertEqual((status, result), (0, b"0000000000000006\n"))
        finally:
            os.close(path_only)

    def test_report_identifies_the_translator_and_unedited_assembly(self):
        source = self.source("ordinary.c", b"#pragma megados role program\n"
                             b"struct small { unsigned x; };\nstruct wide { long x; };\n"
                             b"static struct small a;\nstatic struct wide b;\n"
                             b"long program_main(void) { return 17; }\n")
        built = self.build(source)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        evidence = Path(built.stdout.decode().strip())
        report = json.loads((evidence / "report.json").read_text())
        compiler = evidence / "CC"
        translated = subprocess.run([compiler, "32768", "4096"], input=source.read_bytes(),
                                    capture_output=True, timeout=10, check=True)
        self.assertEqual((evidence / "0.s").read_bytes(), translated.stdout)
        self.assertEqual((evidence / "0.cc.log").read_bytes(), translated.stderr)
        self.assertIn(b"source=168 assembly=", translated.stderr)
        role, instructions = translated.stdout.split(b"\n", 1)
        self.assertEqual(role, b".role program")
        adapted = (evidence / "0.elf.s").read_bytes()
        self.assertEqual(instructions.count(b".bss\n"), 2)
        self.assertEqual(adapted.count(b".bss\n.balign 8\n"), 1)
        self.assertEqual(adapted.replace(b".balign 8\n", b""),
                         instructions + b'.section .note.GNU-stack,"",@progbits\n')
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000011\n"))
        translation = report["translations"][0]
        requirements = translation.pop("requirements")
        self.assertEqual(translation,
                         {"source": str(source), "input": "0.source", "compiler": "CC"})
        self.assertEqual(requirements["source_bytes"], len(source.read_bytes()))
        self.assertEqual(requirements["assembly_bytes"], len(translated.stdout))
        self.assertEqual(requirements["workspace_bytes"],
                         requirements["source_bytes"] + requirements["assembly_bytes"])
        self.assertEqual(requirements["objects"], 2)
        self.assertEqual(requirements["functions"], 1)
        for label, path in (("CC", compiler), ("0.source", source), ("image", self.exe)):
            contents = path.read_bytes()
            self.assertEqual(report["artifacts"][label],
                             {"bytes": len(contents), "sha256": hashlib.sha256(contents).hexdigest()})
        self.assertEqual(set(report["tools"]), {"clang", "as", "ld", "objcopy"})
        stages = {stage["stage"]: stage for stage in report["stages"]}
        self.assertEqual(stages["translate 0"]["argv"], [str(compiler), "32768", "4096"])
        self.assertEqual(stages["translate 0"]["returncode"], 0)
        self.assertEqual(stages["combine"]["argv"][1], "-r")
        self.assertEqual(stages["localize"]["argv"][1], "--keep-global-symbol=program_main")
        self.assertGreater(stages["translate 0"]["elapsed_ns"], 0)
        self.assertEqual(stages["publish"]["returncode"], 0)
        self.assertNotIn("report.json", report["artifacts"])


if __name__ == "__main__":
    unittest.main()
