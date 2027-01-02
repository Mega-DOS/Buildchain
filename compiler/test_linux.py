"""Run native AMD64 Linux programs through production CC.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
import hashlib
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from struct import unpack_from

if __package__:
    from . import full_parts, host
    from .expression_fixture import (EXTRACTED_COMPONENTS,
                                     PARSER as EXPRESSION_PARSER,
                                     SOURCE as EXPRESSION_SOURCE)
    from .output_fixture import INTERFACE, SOURCE
    from .scanner_fixture import SOURCE as SCANNER_SOURCE, SCANNER, function as scanner_function
else:
    import full_parts
    import host
    from expression_fixture import (EXTRACTED_COMPONENTS,
                                    PARSER as EXPRESSION_PARSER,
                                    SOURCE as EXPRESSION_SOURCE)
    from output_fixture import INTERFACE, SOURCE
    from scanner_fixture import SOURCE as SCANNER_SOURCE, SCANNER, function as scanner_function
from shutil import copy2, copytree, which

HERE = Path(__file__).resolve().parent


def scanner_predicates():
    return scanner_function(b"letter") + scanner_function(b"digit")


class LinuxChecks(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.work = Path(workspace.name)
        self.exe = self.work / "program"

    def build(self, *sources, options=(), output=None, cwd=None, environment=None):
        return subprocess.run([sys.executable, "-B", HERE / "linux.py", "-o", output or self.exe,
                               *options, *sources], capture_output=True, timeout=60, cwd=cwd,
                              env=environment)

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

    def compile_cc(self):
        compiler = self.work / "CC"
        if not compiler.exists():
            subprocess.run(host.command(os.environ.get("CLANG", "clang"), compiler), check=True,
                           env=host.clang_environment())
        return compiler

    def counted(self, source, assembly=32768, diagnostic=8192):
        return subprocess.run(
            [self.compile_cc(), str(assembly), str(diagnostic)], input=source,
            capture_output=True, timeout=10)

    def test_directive_after_multiline_comment_uses_its_physical_line(self):
        header = self.source("x.h", b"long helper(void) { return 42; }\n")
        for name, ending in (("lf", b"\n"), ("crlf", b"\r\n"), ("cr", b"\r")):
            with self.subTest(ending=name):
                root = self.source(
                    f"comment-{name}.c",
                    b"#pragma megados role program\n"
                    b"typedef unsigned u; /*x" + ending +
                    b"*/#include \"x.h\"\n"
                    b"long program_main(void){return helper();}\n")
                built = self.build(root)
                self.assertEqual(built.returncode, 0, built.stderr.decode())
                self.assertEqual(self.run_program(), (0, b"", b"", b"000000000000002a\n"))
                self.check_acquired_headers(built, [header])

    def test_cached_header_uses_each_include_spelling_for_quoted_children(self):
        compiler = self.compile_cc()
        for directory in ("first", "second"):
            (self.work / directory).mkdir()
        wrapper = self.source("first/wrapper.h", b'#include "leaf.h"\n')
        alias = self.work / "second/wrapper.h"
        early = self.source("first/leaf.h", b"long early(void) { return 19; }\n")
        tail = self.source("second/leaf.h", b"long tail(void) { return 22; }\n")
        root = self.source("root.c", b'#include "first/wrapper.h"\n'
                           b'#include "second/wrapper.h"\n'
                           b"long program_main(void) { return early() + tail(); }\n")
        for link in (os.link, os.symlink):
            link(wrapper, alias)
            with self.subTest(link=link.__name__, interface="direct"):
                direct = subprocess.run([compiler, "32768", "8192", "--source", root],
                                        capture_output=True, timeout=10)
                self.assertEqual(direct.returncode, 0, direct.stderr.decode())
                self.assertEqual(direct.stdout.count(b"\nearly:\n"), 1)
                self.assertEqual(direct.stdout.count(b"\ntail:\n"), 1)
            with self.subTest(link=link.__name__, interface="driver"):
                built = self.build(root)
                self.assertEqual(built.returncode, 0, built.stderr.decode())
                evidence = Path(built.stdout.decode().strip())
                self.assertEqual((evidence / "0.s").read_bytes(), direct.stdout)
                self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000029\n"))
                self.check_acquired_headers(built, [wrapper, early, tail])
            alias.unlink()

        os.link(wrapper, alias)
        root.write_bytes(b'#include "first/wrapper.h"\n#include "second/wrapper.h"\n'
                         b"long program_main(void) { return early(); }\n")
        command = [compiler, "32768", "8192", "--source", root, "-I", self.work]
        wrapper.write_bytes(b'#pragma once\n#include "leaf.h"\n')
        once = subprocess.run(command, capture_output=True, timeout=10, check=True)
        self.assertEqual(once.stdout.count(b"\nearly:\n"), 1)
        self.assertNotIn(b"\ntail:\n", once.stdout)
        wrapper.write_bytes(b'#include <second/wrapper.h>\n')
        cycle = subprocess.run(command, capture_output=True, timeout=10)
        self.assertEqual(cycle.returncode, 1)
        self.assertIn(b"recursive include\r\n", cycle.stderr)
        self.assertEqual(cycle.stdout, b"")

    def check_acquired_headers(self, built, originals):
        evidence = Path(built.stdout.decode().strip())
        report = json.loads((evidence / "report.json").read_text())
        headers = report["translations"][0]["headers"]
        self.assertEqual(len(headers), len(originals))
        for header, original in zip(headers, originals):
            data = original.read_bytes()
            info = original.stat()
            self.assertEqual(header, {"path": str(original), "input": "0.headers",
                                      "offset": header["offset"],
                                      "source_offset": header["source_offset"],
                                      "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                                      "device": info.st_dev, "inode": info.st_ino})
            capture = (evidence / header["input"]).read_bytes()
            start = header["offset"]
            self.assertEqual(capture[start:start + header["bytes"]], data)

    def test_driver_keeps_acquired_header_evidence_on_success_and_failure(self):
        root = self.source("root.c", b'#include "outer.h"\n#include "last.h"\n'
                           b"long program_main(void) { return early() + tail(); }\n")
        outer = self.source("outer.h", b'#include "early.h"\n')
        early = self.source("early.h", b"long early(void) { return 19; }\n")
        last = self.source("last.h", b"long tail(void) { return 22; }\n")
        success = self.build(root)
        self.assertEqual(success.returncode, 0, success.stderr.decode())
        self.check_acquired_headers(success, [outer, early, last])
        saved = self.exe.read_bytes()
        last.write_bytes(b"long tail(void) { return ; }\n")
        malformed = self.build(root)
        self.assertNotEqual(malformed.returncode, 0)
        self.check_acquired_headers(malformed, [outer, early, last])
        self.assertEqual(self.exe.read_bytes(), saved)

        rejected = b"long tail(void) { return 22; }\0\n"
        last.write_bytes(rejected)
        invalid = self.build(root)
        self.assertNotEqual(invalid.returncode, 0)
        evidence = Path(invalid.stdout.decode().strip())
        self.assertEqual((evidence / "0.cc.log").read_bytes(),
                         f"{last}:1 - invalid byte\r\n".encode())
        self.assertEqual((evidence / "0.s").read_bytes(), b"")
        self.check_acquired_headers(invalid, [outer, early, last])
        self.assertEqual(self.exe.read_bytes(), saved)

        last.unlink()
        missing = self.build(root)
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn(b"missing header", missing.stderr)
        self.check_acquired_headers(missing, [outer, early])
        self.assertEqual(self.exe.read_bytes(), saved)

    def test_direct_cc_detects_a_failed_output_write_on_short_translations(self):
        compiler = self.compile_cc()
        text = b"long program_main(void) { return 7; }\n"
        root = self.source("root.c", text)
        for options, data in (((), text), (("--source", root), b"")):
            with self.subTest(options=options), open("/dev/full", "wb") as full:
                log_limit = "8192" if options else "4096"
                refused = subprocess.run([compiler, "32768", log_limit, *options], input=data,
                                         stdout=full, stderr=subprocess.PIPE, timeout=10)
                self.assertEqual(refused.returncode, 1)
                expected = (b"byte %d - output full\r\n" % len(text) if not options else
                            f"{root}:2 - output full\r\n".encode())
                self.assertEqual(refused.stderr, expected)
        reader, writer = os.pipe()
        os.close(reader)
        with os.fdopen(writer, "wb") as closed_pipe:
            refused = subprocess.run([compiler, "32768", "8192", "--source", root],
                                     stdout=closed_pipe, stderr=subprocess.PIPE, timeout=10)
        self.assertEqual(refused.returncode, 1)
        self.assertEqual(refused.stderr, f"{root}:2 - output full\r\n".encode())

    def test_direct_cc_refuses_its_own_evidence_as_source(self):
        compiler = self.compile_cc()
        body = b"long program_main(void) { return 7; }\n"
        fd_source = self.source("fd.c", b"#include <3>\n" + body)
        alias_source = self.source("alias.c", b'#include "leaf.h"\n' + body)
        alias = self.work / "leaf.h"
        for source, option, name in ((fd_source, "--header-evidence", "fd.headers"),
                                     (alias_source, "--header-evidence", "alias.headers"),
                                     (alias_source, "--snapshot", "alias.source")):
            artifact = self.work / name
            with self.subTest(artifact=name):
                alias.symlink_to(artifact)
                refused = subprocess.run([compiler, "32768", "8192", "--source", source,
                                          option, artifact, "-I", "/proc/self/fd"],
                                         capture_output=True, timeout=10)
                alias.unlink()
                self.assertEqual(refused.returncode, 1)
                self.assertEqual(refused.stderr,
                                 f"{source}:1 - source aliases evidence\r\n".encode())
                self.assertEqual(refused.stdout, b"")
                self.assertEqual(artifact.read_bytes(), source.read_bytes() if option == "--snapshot" else b"")

    def test_driver_rejects_its_header_capture_and_keeps_the_saved_program(self):
        root = self.source("root.c", b"long program_main(void) { return 41; }\n")
        built = self.build(root)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000029\n"))
        saved = self.exe.read_bytes()
        root.write_bytes(b'#include "leaf.h"\nlong program_main(void) { return 42; }\n')
        leaf = self.work / "leaf.h"
        leaf.symlink_to("/proc/self/fd/3")
        refused = self.build(root)
        self.assertNotEqual(refused.returncode, 0)
        evidence = Path(refused.stdout.decode().strip())
        self.assertEqual((evidence / "0.cc.log").read_bytes(),
                         f"{root}:1 - source aliases evidence\r\n".encode())
        self.assertEqual((evidence / "0.headers").read_bytes(), b"")
        self.assertEqual((evidence / "0.s").read_bytes(), b"")
        self.assertEqual(self.exe.read_bytes(), saved)
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000029\n"))
        leaf.unlink()
        self.source("leaf.h", b"/* original header */\n")
        retry = self.build(root)
        self.assertEqual(retry.returncode, 0, retry.stderr.decode())
        self.check_acquired_headers(retry, [leaf])
        self.assertEqual(self.run_program(), (0, b"", b"", b"000000000000002a\n"))

    def test_direct_cc_keeps_evidence_out_of_closed_standard_streams(self):
        compiler = self.compile_cc()
        body = b"long program_main(void) { return 7; }\n"
        root = self.source("root.c", body)
        command = [compiler, "32768", "8192", "--source", root]
        normal = subprocess.run(command, capture_output=True, timeout=10, check=True)
        for stream in (1, 2):
            for artifacts in (("capture",), ("snapshot",), ("capture", "snapshot")):
                with self.subTest(stream=stream, artifacts=artifacts):
                    case = self.work / f"{stream}-{'-'.join(artifacts)}"
                    case.mkdir()
                    paths = {kind: case / kind for kind in artifacts}
                    options = [part for kind, path in paths.items() for part in
                               ("--header-evidence" if kind == "capture" else "--snapshot", path)]
                    refused = subprocess.run(["sh", "-c", f'exec "$@" {stream}>&-', "sh",
                                              *command, *options], capture_output=True, timeout=10)
                    self.assertEqual(refused.returncode, stream)
                    self.assertEqual(refused.stdout, b"" if stream == 1 else normal.stdout)
                    self.assertEqual(refused.stderr, f"{root}:2 - output full\r\n".encode()
                                     if stream == 1 else b"")
                    for kind, path in paths.items():
                        self.assertEqual(path.read_bytes(), b"" if kind == "capture" else body)
    def source_at(self, name, body, mark, offset):
        request = b"#pragma megados role program\n/*"
        tail = b"*/\n"
        padding = offset - len(request) - len(tail) - body.index(mark)
        self.assertGreaterEqual(padding, 0)
        contents = request + b"x" * padding + tail + body
        self.assertEqual(contents.index(mark), offset)
        return self.source(name, contents)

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

    def check_full_program(self, source, answer, invalid):
        good = self.source("full.c", source)
        built = self.build(good)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        expected = (0, b"", b"", b"%016x\n" % answer)
        self.assertEqual(self.run_program(), expected)
        assembly = self.counted(source)
        self.assertEqual(assembly.returncode, 0, assembly.stderr.decode())
        for malformed, mark, diagnostic in invalid:
            with self.subTest(malformed=malformed):
                refused = self.counted(malformed)
                self.assertEqual((refused.returncode, refused.stdout), (1, b""))
                self.assertEqual(refused.stderr, b"byte %d - %s\r\n" %
                                 (malformed.index(mark), diagnostic))
        retry = self.counted(source)
        self.assertEqual((retry.returncode, retry.stdout, retry.stderr),
                         (0, assembly.stdout, assembly.stderr))
        self.assertEqual(self.run_program(), expected)

    def test_record_array_member_layout_and_indexing(self):
        source = (
            b"struct item{char tag;char name[3];unsigned words[2];unsigned tail;};"
            b"static struct item table[2];"
            b"static unsigned bump(unsigned i){return i+1;}"
            b"long program_main(void){struct item *p=&table[1];"
            b"table[0].tail=7;p->name[bump(1)]=bump(2);"
            b"table[bump(0)].words[1]=bump(4);p->tail=9;"
            b"return sizeof(struct item)+__builtin_offsetof(struct item,words)+"
            b"table[0].tail+table[1].name[2]+p->words[bump(0)]+p->tail;}")
        self.check_full_program(source, 16 + 4 + 7 + 3 + 5 + 9, (
            (source.replace(b"name[2]", b"name[3]"), b"3]+p", b"invalid array index"),
            (source.replace(b"words[1]", b"words[2]"), b"2]=bump", b"invalid array index"),
            (source.replace(b"char name[3]", b"char name[0]"), b"0]", b"expected array extent"),
            (source.replace(b"words[2]", b"words[1073741824]"), b"words[", b"record size limit"),
            (source.replace(b"char name", b"const char name"), b"name[bump", b"const field"),
        ))

    def test_inferred_static_extents_and_zero_initializers(self):
        source = (
            b"static unsigned values[] = {0,0,0,};"
            b"static unsigned count = 0;"
            b"long program_main(void){values[2]=7;return values[2]+values[1]+count;}")
        self.check_full_program(source, 7, (
            (source.replace(b"values[2]=7", b"values[3]=7"), b"3]=7", b"invalid array index"),
            (source.replace(b"[]", b"[2]"), b"0,};", b"too many initializers"),
            (source.replace(b" = {0,0,0,}", b""), b";", b"expected initializer"),
            (source.replace(b"{0,0,0,}", b"{}"), b"}", b"expected initializer"),
            (source.replace(b"count = 0", b"count = 1"), b"1;", b"expected zero initializer"),
        ))

    def test_designated_record_strings_and_mutable_static_data(self):
        source = (
            b"struct entry{unsigned first;char text[5];unsigned last;};"
            b'static char plain[]="x" "y";'
            b'static struct entry rows[]={{.text="a\\nb",0},{.text="12345",}};'
            b'long program_main(void){rows[0].text[0]=7;plain[1]=5;'
            b"return rows[0].first+rows[0].text[0]+rows[0].text[1]+"
            b"rows[0].text[2]+rows[0].text[3]+rows[0].text[4]+rows[0].last+"
            b"rows[1].text[4]+rows[1].last+plain[1]+plain[2];}")
        self.check_full_program(source, 7 + 10 + 98 + 53 + 5, (
            (source.replace(b"rows[]", b"rows[1]"), b'{.text="1', b"too many initializers"),
            (source.replace(b"plain[2]", b"plain[3]"), b"3];", b"invalid array index"),
            (source.replace(b"12345", b"123456"), b'"123456"', b"string too long"),
            (source.replace(b".text=", b".missing="), b"missing", b"unknown field"),
            (source.replace(b".text=", b".last="), b'"a', b"expected zero initializer"),
            (source.replace(b",0}", b",0,0}"), b"0}", b"too many initializers"),
        ))

    def test_initialized_data_limit_and_retry(self):
        source = (b'static char bytes[131072]="A";'
                  b"long program_main(void){return bytes[0]+bytes[131071];}")
        self.check_full_program(source, 65, (
            (source.replace(b"131072", b"131073"), b"bytes[", b"data limit"),
        ))

    def test_checked_constant_array_extent_expressions(self):
        source = (
            b"enum { WIDTH=3, COUNT=2 };"
            b"struct row {char text[WIDTH+1];unsigned tag;};"
            b"static struct row rows[1+COUNT*(WIDTH-1)];"
            b"long program_main(void){rows[4].text[3]=42;"
            b"return rows[4].text[3]+sizeof(struct row);}")
        self.check_full_program(source, 50, (
            (source.replace(b"4].text", b"5].text"), b"5]", b"invalid array index"),
            (source.replace(b"WIDTH+1", b"COUNT-2"), b"COUNT-2", b"expected array extent"),
            (source.replace(b"WIDTH+1", b"2147483648u*2"), b"*2", b"array extent overflow"),
            (source.replace(b"WIDTH+1", b"4294967295u+1"), b"+1", b"array extent overflow"),
            (source.replace(b"WIDTH+1", b"0-1"), b"-1", b"array extent overflow"),
            (b"static unsigned n;" + source.replace(b"WIDTH+1", b"n"),
             b"n];", b"expected array extent"),
        ))

    def test_for_declaration_increment_continue_and_scope(self):
        source = (
            b"long program_main(void){unsigned sum=0;"
            b"for(unsigned i=0;i<4;++i){if(i==1)continue;"
            b"for(unsigned j=0;j<3;j++){if(j==1)continue;sum+=i+j;}}"
            b"for(unsigned i=5;i<2;i++)sum+=100;"
            b"unsigned i=3;return sum+i;}")
        self.check_full_program(source, 19, (
            (source.replace(b"++i", b"++k"), b"k)", b"unknown local"),
            (source.replace(b"++i", b"+ +i"), b"+ +i", b"expected identifier"),
            (source.replace(b"unsigned i=3;", b""), b"i;}", b"unknown name"),
            (source.replace(b"j++", b"j"), b"){if(j", b"unexpected token"),
        ))

    def test_block_static_arrays_size_const_and_lifetime(self):
        source = (
            b"typedef unsigned char byte;"
            b"static unsigned next(void){static unsigned state[2];"
            b"state[1]=state[1]+1;return state[1]+sizeof(state);}"
            b"long program_main(void){unsigned sum=next();"
            b'{static const byte name[]="a" "b";sum+=sizeof name+name[1];}'
            b'{static const char name[]="c";sum+=name[0];}'
            b"return sum+next();}")
        self.check_full_program(source, 9 + 3 + 98 + 99 + 10, (
            (source.replace(b"sum+=name[0]", b"name[0]=1"), b"name[0]", b"const object"),
            (source.replace(b"return sum+", b"return name[0]+"), b"name[0]+", b"unknown name"),
            (source.replace(b"sizeof name", b"sizeof bad"), b"bad", b"unknown object"),
        ))

    def test_discarded_call_executes_once(self):
        source = (b"static unsigned count;"
                  b"static unsigned bump(unsigned x){count+=x;return 0;}"
                  b"long program_main(void){bump(42);return count;}")
        self.check_full_program(source, 42, (
            (source.replace(b"bump(42)", b"bump()"), b");return", b"too few arguments"),
            (source.replace(b"bump(42)", b"bump(42)+1"), b"+1", b"unexpected token"),
        ))

    def test_compatible_pointer_choice(self):
        source = (
            b"static char text[2];"
            b"static long first(const char *s){return s?s[0]:0;}"
            b'long program_main(void){text[0]=5;return first(1?text:"z")+first(0?0:"A");}')
        self.check_full_program(source, 70, (
            (source.replace(b"0?0:", b"0?1:"), b'1:"A"', b"incompatible pointer"),
            (source.replace(b"char text", b"unsigned char text"),
             b'text:"z"', b"incompatible pointer"),
        ))

    def test_flat_condition_chain_and_nested_control(self):
        branches = [b"if(x==%d) v=%d;" % (i, i + 1) for i in range(24)]
        source = (b"static unsigned pick(unsigned x){unsigned v=0;"
                  + b"else ".join(branches) + b"else v=7;return v;}"
                  b"long program_main(void){return pick(0)+pick(23)+pick(24);}")
        self.check_full_program(source, 32, (
            (source.replace(b"x==23", b"x=="), b") v=24", b"expected identifier"),
        ))

    def test_local_character_pointers_and_member_array_decay(self):
        source = (
            b"struct row{unsigned head;char request[4];};"
            b'static struct row rows[]={{.request="abc"}};'
            b"static long sum(const char *s){return s[0]+s[1];}"
            b"long program_main(void){struct row *row=&rows[0];"
            b"const char *request=rows[0].request;char *p=row->request;"
            b"p[1]=2;return sum(request)+row->request[1]+request[2];}")
        self.check_full_program(source, 200, (
            (source.replace(b"p[1]=2", b"request[1]=2"), b"request[1]=", b"const pointer"),
            (source.replace(b"p=row->request", b"p=request"),
             b"request;p[", b"incompatible pointer"),
            (source.replace(b"char request", b"const char request"),
             b"request;p[", b"incompatible pointer"),
        ))

    def test_nullptr_resets_a_static_pointer(self):
        source = (
            b"static const char *message;"
            b"static unsigned seen(const char *s){return !s;}"
            b'long program_main(void){message="present";unsigned result=seen(message);'
            b"message=nullptr;return result+seen(message)+seen(nullptr);}")
        self.check_full_program(source, 2, (
            (source.replace(b"message=nullptr", b"char *drop=message"),
             b"message;return", b"incompatible pointer"),
            (source.replace(b"message=nullptr", b"result=nullptr"),
             b"nullptr;", b"pointer used as integer"),
            (source.replace(b"message=nullptr", b"message=1"),
             b"1;", b"incompatible pointer"),
        ))

    def test_record_zero_lists_require_record_boundaries(self):
        source = (b"struct P{unsigned a,b;};static struct P p[]={{0,0}};"
                  b"long program_main(void){return sizeof p;}")
        self.check_full_program(source, 8, (
            (source.replace(b"{{0,0}}", b"{0,0}"), b"0};", b"expected braced record"),
        ))

    def test_nested_zero_requires_a_boundary_before_the_next_member(self):
        source = (b"struct I{unsigned first;char inner[2];};"
                  b"struct R{struct I sub;char outer[2];};"
                  b'static struct R rows[]={{.sub=0,.outer="x"}};'
                  b"long program_main(void){return rows[0].outer[0];}")
        ambiguous = source.replace(b".outer=", b"")
        self.check_full_program(source, 120, (
            (ambiguous.replace(b".sub=", b""), b'"x"', b"expected braced member"),
            (ambiguous, b'"x"', b"expected braced member"),
            (ambiguous.replace(b"struct I sub", b"unsigned sub[2]"),
             b'"x"', b"expected braced member"),
            (ambiguous.replace(b"struct I sub", b"struct I sub[2]"),
             b'"x"', b"expected braced member"),
        ))

    def test_static_enum_size_alignment_and_access_use_unsigned_int(self):
        source = (b"enum E{Z,X=10};static enum E e;static enum E a[2];"
                  b"long program_main(void){e=X;a[1]=e+10;"
                  b"return sizeof e+sizeof a+e+a[0]+a[1];}")
        self.check_full_program(source, 42, (
            (source.replace(b"a[1]=e", b"a[2]=e"), b"2]=e", b"invalid array index"),
            (source.replace(b"static enum E a", b"enum F{Y};static enum F e;static enum E a"),
             b"e;static enum E a", b"incompatible object"),
        ))

    def test_octal_escapes_in_static_and_ordinary_strings(self):
        source = (br'static unsigned char s[]="\012\08\12\1\3771";'
                  br'static unsigned first(const char *p){return p[0];}'
                  br'long program_main(void){return sizeof s+s[0]+s[1]+s[2]+s[3]+'
                  br's[4]+s[5]+s[6]+s[7]+first("\012")+first("\10")+first("\7");}')
        self.check_full_program(source, 8 + 10 + 56 + 10 + 1 + 255 + 49 + 10 + 8 + 7, (
            (source.replace(br"\377", br"\400"), b"400", b"string escape overflow"),
            (source.replace(br"\7", br"\777"), b"777", b"string escape overflow"),
            (source.replace(br"\7", br"\8"), b'8");', b"unsupported string escape"),
        ))

    def test_fifth_argument_must_be_an_integer_literal(self):
        source = (b"static long sum(long a,long b,long c,long d,long e){return a+b+c+d+e;}"
                  b"long program_main(void){return sum(1,2,3,4,32);}")
        self.check_full_program(source, 42, (
            (source.replace(b"32)", b"nullptr)"), b"nullptr", b"unsupported fifth argument"),
        ))

    def test_const_record_storage_does_not_decay_to_mutable(self):
        source = (b"struct P{char name[2];};static struct P rows[2];"
                  b"long program_main(void){const struct P *p=rows;"
                  b"const char *s=p->name;return s[0];}")
        self.check_full_program(source, 0, (
            (source.replace(b"static struct", b"static const struct"),
             b"rows[2]", b"expected pointer"),
            (source.replace(b"struct P rows[2]", b"struct P const row")
             .replace(b"p=rows", b"p=&row"), b"row;", b"expected pointer"),
            (source.replace(b"const char *s", b"char *s"), b"name;return", b"incompatible pointer"),
        ))

    def test_block_static_and_automatic_redeclarations_conflict_both_ways(self):
        source = (b"long program_main(void){{static unsigned a[2];}"
                  b"unsigned a=1;return a;}")
        self.check_full_program(source, 1, (
            (source.replace(b"{{", b"{").replace(b";}", b";", 1),
             b"a=1", b"duplicate local"),
            (b"long program_main(void){unsigned a=1;static unsigned a[2];return a;}",
             b"a[2]", b"duplicate local"),
            (b"static unsigned a[2];unsigned a=1;long program_main(void){return 0;}",
             b"a=1", b"object name conflict"),
        ))

    def test_full_profile_counted_source_uses_the_header_inventory(self):
        # This separately exercises the fixed composition, including its
        # conditional directives inside functions. The Linux self-host
        # pipeline uses the ordinary source tree and its hosted adapters.
        full_source = full_parts.source()
        self.assertEqual(full_source.index(b"[29]"), 1882)
        compiler = self.work / "CC"
        command = host.command(os.environ.get("CLANG", "clang"), compiler)
        command[1:1] = ["-DCC_HOST_FUNCTIONS=256", "-DCC_HOST_OBJECTS=128",
                        "-DCC_HOST_SPACE=2097152", "-DCC_HOST_OUTPUT=1048576"]
        subprocess.run(command, check=True, env=host.clang_environment())
        self.assertEqual(full_source.index(b"#ifndef CC_HOSTED"), 3468)
        refused = self.counted(full_source, 1048576, 65536)
        self.assertEqual((refused.returncode, refused.stdout, refused.stderr),
                         (1, b"", b"byte 3468 - expected type\r\n"))
        accepted = self.counted(full_source + b"\x1eH\n", 1048576, 65536)
        self.assertEqual(accepted.returncode, 0, accepted.stderr.decode())
        self.assertEqual(accepted.stdout.count(b"\nstream_main:\n"), 1)
        self.assertEqual(len(accepted.stdout), 741133)
        self.assertIn(b"source=116896 assembly=741133 peak_nodes=824\r\ncompiled\r\n",
                      accepted.stderr)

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
        refused = self.counted(conflicting_bytes)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn(b"byte %d - conflicting linkage\r\n" %
                      conflicting_bytes.index(b"wrong", conflicting_bytes.index(b"wrong") + 1),
                      refused.stderr)

        missing_bytes = (b"static long absent(long);"
                         b"long program_main(void){return absent(1);}")
        refused = self.counted(missing_bytes)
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
        refused = self.counted(invalid_bytes)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn(b"byte %d - invalid array index\r\n" %
                      invalid_bytes.index(b"2].value"), refused.stderr)
        scalar_bytes = (b"static unsigned long words[2]={0};"
                        b"long program_main(void){words[2]=1;return 0;}")
        refused = self.counted(scalar_bytes)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn(b"byte %d - invalid array index\r\n" %
                      scalar_bytes.index(b"2]=1"), refused.stderr)
        rebuilt = self.build(source)
        self.assertEqual(rebuilt.returncode, 0, rebuilt.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000044\n"))

    def test_production_expression_parser_typed_ir_failures_bounds_and_retry(self):
        component_hashes = {
            "tokens": "9b1f03a8a870a6fcb76cf8043e9e920a510f67752c3d7d0bc12e59f36acfc047",
            "integers": "7a6460559fb51b76f6d7262ef434904d71617b9e65fbf126a2c9a2b3d211f1af",
            "nodes": "9b4108414bc89e32a28029ccbacecb5955ab281c2be22aee7758207915b7a52a",
            "records": "01e87442cea4501e2c6c832a25c27f3cbc268d29dcd8c3dbc6d0b98f671bee2c",
            "locals": "f6a1246bfa72e79adef08937ce6e0c7ab71772414e0c3b542337b14ed78d892b",
            "storage": "b2c76012086288711814fa45144f9e07ccbfb0d58a5f23e89b565ea69b218c82",
            "enums": "b85f1206c55bddcc4878a58328a40f58b2198b03672e33ff1e1bc689bd2c1503",
            "parameters": "42e06f4b4f7f2954597680d625e7a8f8d0f7cdc8cb8e1cc6dd296314538fe24f",
            "parser": "b5aa3da7bc217e53e15df04a0d20f51513c00820de79d585cd01076e522c04f2",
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

        def hosted(workspace=1048576, nodes=1024, objects=64, functions=73,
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
        exact_functions = requirements["functions"] + 4
        exact_assembly = requirements["assembly_bytes"]
        exact_log = (evidence / "0.cc.log").stat().st_size
        self.assertEqual((requirements["source_bytes"], exact_workspace, exact_nodes,
                          exact_objects, requirements["functions"]),
                         (len(EXPRESSION_SOURCE), 316681, 825, 64, 69))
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
                        frame(b"next") + frame(b"raw_next") + frame(b"trivia"))
        self.assertEqual(parser_stack, 30800)

        exact = hosted(exact_workspace, exact_nodes, exact_objects, exact_functions,
                       exact_assembly, exact_log)
        fitted = self.build(source, options=exact)
        self.assertEqual(fitted.returncode, 0, fitted.stderr.decode())
        fitted_image = self.exe.read_bytes()
        for label, options, why in (
                ("workspace", hosted(exact_workspace - 1, exact_nodes, exact_objects,
                                     exact_functions,
                                     exact_assembly, exact_log), b"workspace full"),
                ("nodes", hosted(exact_workspace, exact_nodes - 1, exact_objects,
                                 exact_functions,
                                 exact_assembly, exact_log), b"IR limit"),
                ("objects", hosted(exact_workspace, exact_nodes, exact_objects - 1,
                                   exact_functions,
                                   exact_assembly, exact_log), b"object limit"),
                ("functions", hosted(exact_workspace, exact_nodes, exact_objects,
                                     exact_functions - 1,
                                     exact_assembly, exact_log), b"function limit"),
                ("assembly", hosted(exact_workspace, exact_nodes, exact_objects,
                                    exact_functions,
                                    exact_assembly - 1, exact_log), b"output full")):
            with self.subTest(capacity=label):
                refused = self.build(source, options=options)
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn(why, refused.stderr)
                self.assertEqual(self.exe.read_bytes(), fitted_image)

        refused = self.build(source, options=hosted(
            exact_workspace, exact_nodes, exact_objects, exact_functions,
            exact_assembly, exact_log - 1))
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
        compiler = self.compile_cc()

        def supplied(ending):
            main = (b"typedef long prior;/*x" + ending + b"*/#include \"h\"" + ending +
                    b"result program_main(void){return 7;}")
            return main + b"\x1eH\nh\n" + header + b"\x1e"

        assemblies = []
        for name, ending in (("lf", b"\n"), ("crlf", b"\r\n"), ("cr", b"\r")):
            with self.subTest(ending=name):
                built = subprocess.run(
                    [compiler, "32768", "8192"], input=supplied(ending),
                    capture_output=True, timeout=10)
                self.assertEqual(built.returncode, 0, built.stderr.decode())
                assemblies.append(built.stdout)

        built = subprocess.run(
            [compiler, "32768", "8192"], input=supplied(b"\n"),
            capture_output=True, timeout=10)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(assemblies, [built.stdout] * 3)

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
        refused = self.counted(over_bytes)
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
            b"long e=5;long f=6;long g=7;long h=8;"
            b"long i=9;long j=10;long k=11;long l=12;"
            b"long m=13;long n=14;long o=15;long p=16;return a+h+p;}")
        built = self.build(local_fit)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000019\n"))
        saved = self.exe.read_bytes()

        local_over_bytes = local_fit.read_bytes().replace(b"return", b"long q=17;return")
        refused = self.counted(local_over_bytes)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn(b"byte %d - local limit\r\n" % local_over_bytes.index(b"q=17"),
                      refused.stderr)
        self.assertEqual(self.exe.read_bytes(), saved)

        retried = self.build(local_fit)
        self.assertEqual(retried.returncode, 0, retried.stderr.decode())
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
        refused = self.counted(bss_over_bytes)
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
        refused = self.counted(malformed_bytes)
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
        line = bad_program[:at].count(b"\n") + 1
        diagnostic = f"{bad}:{line} - incompatible pointer\r\n".encode()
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
        end_line = program.count(b"\n") + 1
        self.assertEqual((failed / "0.cc.log").read_bytes(),
                         f"{source}:{end_line} - output full\r\n".encode())
        self.assertEqual(assembly[-1:], b"\n")
        self.assertEqual(self.exe.read_bytes(), original)
        self.assertEqual(self.run_program(), expected)

        rebuilt = self.build(source, options=("--stream", "--assembly-limit", str(len(assembly))))
        self.assertEqual(rebuilt.returncode, 0, rebuilt.stderr.decode())
        clean = Path(rebuilt.stdout.decode().strip())
        self.assertEqual((clean / "0.s").read_bytes(), assembly)
        self.assertEqual(self.run_program(), expected)

    def test_original_named_root_reads_a_late_quoted_header(self):
        sources = self.work / "src"
        sources.mkdir()
        root = self.source("src/root.c", b"long early(void) { return 19; }\n"
                           b'#include "tail.h"\n'
                           b"long program_main(void) { return early() + tail(); }\n")
        tail = self.source("src/tail.h", b"long tail(void) { return 22; }\n")

        built = self.build(root, cwd=self.work)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        evidence = Path(built.stdout.decode().strip())
        report = json.loads((evidence / "report.json").read_text())
        translation = next(stage for stage in report["stages"] if stage["stage"] == "translate 0")
        self.assertEqual(translation["argv"], [str(evidence / "CC"), "32768", "8192",
                                                "--source", str(root), "--snapshot",
                                                str(evidence / "0.source"), "--header-evidence",
                                                str(evidence / "0.headers"), "--protect-output", str(self.exe)])
        assembly = (evidence / "0.s").read_bytes()
        self.assertLess(assembly.index(b"early:\n"), assembly.index(b"tail:\n"))
        self.assertLess(assembly.index(b"tail:\n"), assembly.index(b"program_main:\n"))
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000029\n"))
        self.assertEqual((evidence / "0.source").read_bytes(), root.read_bytes())
        root_bytes = root.read_bytes()
        saved_image = self.exe.read_bytes()

        tail.unlink()
        refused = self.build(root, cwd=self.work)
        self.assertNotEqual(refused.returncode, 0)
        refused_evidence = Path(refused.stdout.decode().strip())
        self.assertEqual((refused_evidence / "0.cc.log").read_bytes(),
                         f"{root}:2 - missing header\r\n".encode())
        self.assertEqual((refused_evidence / "0.s").read_bytes(), b"")
        self.assertEqual(self.exe.read_bytes(), saved_image)
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000029\n"))

        tail.write_bytes(b"long tail(void) { return 23; }\n")
        rebuilt = self.build(root, cwd=self.work)
        self.assertEqual(rebuilt.returncode, 0, rebuilt.stderr.decode())
        self.assertEqual(root.read_bytes(), root_bytes)
        self.assertEqual(self.run_program(), (0, b"", b"", b"000000000000002a\n"))

        refused = self.build(root, output=tail, cwd=self.work)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn(b"output aliases input source", refused.stderr)
        self.assertEqual(tail.read_bytes(), b"long tail(void) { return 23; }\n")

    def test_search_order_and_shared_workspace_with_a_late_named_file(self):
        for directory in ("src", "first", "second"):
            (self.work / directory).mkdir()
        root = self.source("src/root.c", b"long early(void) { return 19; }\n"
                           b"typedef unsigned boundary;\n"
                           b'#include <tail.h>\n'
                           b"long program_main(void) { return early() + tail(); }\n")
        self.source("src/tail.h", b"#error local copy\n")
        self.source("second/tail.h", b"#error second root\n")
        header = b"long tail(void) { return 22; }\n"
        tail = self.source("first/tail.h", header)
        search = ("-I", "first", "-I", "second")
        built = self.build(root, options=("--workspace-limit", "40960", *search), cwd=self.work)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000029\n"))
        evidence = Path(built.stdout.decode().strip())
        assembly = (evidence / "0.s").read_bytes()

        command = [evidence / "CC", "32768", "8192", "--source", root, *search]
        remaining = 40960 - root.stat().st_size - len(header) - len(assembly)
        tail.write_bytes(header + b" " * remaining)
        exact = subprocess.run(command, cwd=self.work, stdin=subprocess.DEVNULL,
                               capture_output=True, timeout=10, check=True)
        self.assertEqual(exact.stdout, assembly)

        # Overflow once during emission, then during header acquisition.
        # The typedef separates early's closing brace from include lookahead.
        # The second source would fit before early's assembly occupies space.
        assembly_before_header = assembly.index(b" retq\n") + len(b" retq\n")
        overflow_during_read = len(assembly) - assembly_before_header + 1
        for extra, line in ((1, 5), (overflow_during_read, 3)):
            with self.subTest(extra=extra):
                tail.write_bytes(header + b" " * (remaining + extra))
                refused = subprocess.run(command, cwd=self.work, stdin=subprocess.DEVNULL,
                                         capture_output=True, timeout=10)
                self.assertEqual(refused.returncode, 1)
                self.assertEqual(refused.stderr,
                                 f"{root}:{line} - workspace full\r\n".encode())
                self.assertEqual(refused.stdout, b"")

    def test_named_failures_report_originating_file_and_physical_line(self):
        compiler = self.compile_cc()

        root = self.source("root.c", b"/* physical line one */\r\n\r\n"
                           b'#include "outer.h"\r\n'
                           b"long program_main(void) { return 42; }\r\n")
        outer = self.source("outer.h", b"/* an include in a comment is inert:\n"
                            b'#include "ignored.h" */\n'
                            b'#include "missing.h"\n')
        command = [compiler, "32768", "8192", "--source", root]
        missing = subprocess.run(command, capture_output=True, timeout=10)
        self.assertEqual(missing.returncode, 1)
        self.assertEqual(missing.stdout, b"")
        self.assertEqual(missing.stderr, f"{outer}:3 - missing header\r\n".encode())

        outer.write_bytes(b'#include "cycle.h"\n')
        cycle = self.source("cycle.h", b"\r\n/* line two */\r\n#include \"outer.h\"\r\n")
        recursive = subprocess.run(command, capture_output=True, timeout=10)
        self.assertEqual(recursive.returncode, 1)
        self.assertEqual(recursive.stderr, f"{cycle}:3 - recursive include\r\n".encode())

        outer.write_bytes(b'#include "depth-0.h"\n')
        depth = []
        for index in range(31):
            contents = (f'#include "depth-{index + 1}.h"\n'.encode() if index < 30
                        else b"/* not reached */\n")
            depth.append(self.source(f"depth-{index}.h", contents))
        excessive = subprocess.run(command, capture_output=True, timeout=10)
        self.assertEqual(excessive.returncode, 1)
        self.assertEqual(excessive.stderr, f"{depth[29]}:1 - header limit\r\n".encode())

        repeated = self.source("repeated.h", b"/* empty declaration stream */\n")
        root.write_bytes((b'#include "repeated.h"\n' * 33) +
                         b"long program_main(void) { return 42; }\n")
        bounded = subprocess.run(command, capture_output=True, timeout=10)
        self.assertEqual(bounded.returncode, 1)
        self.assertEqual(bounded.stderr, f"{root}:33 - include limit\r\n".encode())

        root.write_bytes(b'#include "boundary.h"\n'
                         b'#include "after.h"\n'
                         b"long program_main(void) { return 42; }\n")
        boundary = self.source("boundary.h", b"/* comment cannot cross the physical EOF")
        self.source("after.h", b" */\n")
        unterminated = subprocess.run(command, capture_output=True, timeout=10)
        self.assertEqual(unterminated.returncode, 1)
        self.assertEqual(unterminated.stderr, f"{boundary}:1 - unterminated comment\r\n".encode())

    def test_named_location_failure_keeps_program_and_correction_retries(self):
        root = self.source("root.c", b'#include "answer.h"\n'
                           b"long program_main(void) { return answer(); }\n")
        answer = self.source("answer.h", b"long answer(void) { return 41; }\n")
        built = self.build(root)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000029\n"))
        saved = self.exe.read_bytes()

        answer.write_bytes(b"\nlong answer(void) { return ; }\n")
        refused = self.build(root)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn(f"{answer}:2 - expected identifier\r\n".encode(), refused.stderr)
        self.assertEqual(self.exe.read_bytes(), saved)
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000029\n"))

        answer.write_bytes(b"\nlong answer(void) { return 42; }\n")
        retried = self.build(root)
        self.assertEqual(retried.returncode, 0, retried.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"000000000000002a\n"))

    def test_maximum_root_path_keeps_complete_diagnostic_output_and_retry(self):
        saved_source = self.source("saved.c", b"long program_main(void) { return 41; }\n")
        built = self.build(saved_source)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        saved = self.exe.read_bytes()

        target_directory = 4095 - 1 - len("r.c")
        directory = self.work
        remaining = target_directory - len(str(directory))
        while remaining:
            added = min(256, remaining)
            if remaining - added == 1:
                added -= 1
            self.assertGreaterEqual(added, 2)
            directory /= "d" * (added - 1)
            directory.mkdir()
            remaining -= added
        root = directory / "r.c"
        self.assertEqual(len(str(root)), 4095)
        root.write_bytes(b'#include "missing.h"\nlong program_main(void) { return 42; }\n')

        refused = self.build(root)
        self.assertNotEqual(refused.returncode, 0)
        evidence = Path(refused.stdout.decode().strip())
        expected = f"{root}:1 - header path limit\r\n".encode()
        self.assertEqual((evidence / "0.cc.log").read_bytes(), expected)
        self.assertIn(expected, refused.stderr)
        self.assertEqual(self.exe.read_bytes(), saved)
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000029\n"))

        root.write_bytes(b"long program_main(void) { return 42; }\n")
        retried = self.build(root)
        self.assertEqual(retried.returncode, 0, retried.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"000000000000002a\n"))

    def test_named_root_setup_failures_keep_the_selected_path_and_line(self):
        compiler = self.compile_cc()
        missing = self.work / "absent.c"
        directory = self.work / "directory.c"
        directory.mkdir()
        root = self.source("root.c", b"long program_main(void) { return 42; }\n")
        snapshot = self.source("existing.source", b"keep")
        overflow = self.source("overflow.c", b"\n" * 1048576 + b" ")
        cases = (
            (missing, (), f"{missing}:1 - missing source\r\n".encode()),
            (directory, (), f"{directory}:1 - read failed\r\n".encode()),
            (root, ("--snapshot", snapshot), f"{root}:1 - source snapshot failed\r\n".encode()),
            (overflow, (), f"{overflow}:1048577 - workspace full\r\n".encode()),
        )
        for source, options, expected in cases:
            with self.subTest(source=source.name):
                refused = subprocess.run([compiler, "32768", "8192", "--source", source,
                                          *options], capture_output=True, timeout=10)
                self.assertEqual(refused.returncode, 1)
                self.assertEqual(refused.stdout, b"")
                self.assertEqual(refused.stderr, expected)
        self.assertEqual(snapshot.read_bytes(), b"keep")

    def test_driver_reports_unresolved_sources_after_preserving_saved_output(self):
        saved_source = self.source("saved.c", b"long program_main(void) { return 41; }\n")
        built = self.build(saved_source)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        saved = self.exe.read_bytes()

        missing = self.work / "missing.c"
        dangling = self.work / "dangling.c"
        dangling.symlink_to(self.work / "absent-target.c")
        ordinary = self.source("ordinary", b"not a directory")
        enotdir = ordinary / "child.c"
        for source in (missing, dangling, enotdir):
            with self.subTest(source=source):
                refused = self.build(source)
                self.assertNotEqual(refused.returncode, 0)
                evidence = Path(refused.stdout.decode().strip())
                expected = f"{source}:1 - missing source\r\n".encode()
                self.assertEqual((evidence / "0.cc.log").read_bytes(), expected)
                self.assertIn(expected, refused.stderr)
                self.assertEqual(self.exe.read_bytes(), saved)
                self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000029\n"))

        missing.write_bytes(b"long program_main(void) { return 42; }\n")
        retried = self.build(missing)
        self.assertEqual(retried.returncode, 0, retried.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"000000000000002a\n"))

    def test_linux_bootstrap_cannot_take_a_missing_part_from_the_environment(self):
        private_root = self.work / "private"
        compiler_root = shutil.copytree(HERE, private_root / "compiler", ignore=lambda _path, names: {
            name for name in names if name in {"__pycache__", ".build"}
        })
        support = private_root / "experiments" / "ld"
        support.mkdir(parents=True)
        shutil.copy2(HERE.parent / "experiments" / "ld" / "bootstrap_host.c", support)
        part = compiler_root / "full" / "tokens.inc"
        missing = part.with_suffix(".missing")
        fallback = private_root / "outside" / "full"
        fallback.mkdir(parents=True)
        (fallback / part.name).write_bytes(part.read_bytes())
        part.rename(missing)
        source = self.source("root.c", b"long program_main(void) { return 42; }\n")
        output = self.work / "private-program"
        environment = os.environ.copy()
        environment["CPATH"] = str(fallback.parent)
        refused = subprocess.run(
            [sys.executable, "-B", compiler_root / "linux.py", "-o", output, source],
            capture_output=True, timeout=60, env=environment)
        self.assertNotEqual(refused.returncode, 0)
        evidence = Path(refused.stdout.decode().strip())
        self.assertIn(b"tokens.inc", (evidence / "compiler.sources.log").read_bytes())
        self.assertFalse(output.exists())

        missing.rename(part)
        retried = subprocess.run(
            [sys.executable, "-B", compiler_root / "linux.py", "-o", output, source],
            capture_output=True, timeout=60)
        self.assertEqual(retried.returncode, 0, retried.stderr.decode())

    def test_clang_version_probe_ignores_a_private_default_config(self):
        clang = Path(shutil.which(os.environ.get("CLANG", "clang"))).resolve()
        config = self.work / "clang-config"
        config.mkdir()
        triple = subprocess.check_output(
            [clang, host.NO_DEFAULT_CONFIG, "-dumpmachine"],
            env=host.clang_environment()).decode().strip()
        (config / f"{triple}-clang.cfg").write_text("--definitely-invalid\n")
        wrapper = self.work / "configured-clang"
        wrapper.write_text(
            f"#!/bin/sh\nexec {shlex.quote(str(clang))} "
            f"--config-system-dir={shlex.quote(str(config))} \"$@\"\n")
        wrapper.chmod(0o755)
        hostile = subprocess.run([wrapper, "--version"], capture_output=True, timeout=10)
        self.assertNotEqual(hostile.returncode, 0)
        self.assertIn(b"--definitely-invalid", hostile.stderr)

        built = self.build(HERE / "witness.c", options=("--clang", wrapper))
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        evidence = Path(built.stdout.decode().strip())
        report = json.loads((evidence / "report.json").read_text())
        identify = next(stage for stage in report["stages"] if stage["stage"] == "identify clang")
        self.assertEqual(identify["argv"], [str(wrapper), host.NO_DEFAULT_CONFIG, "--version"])
    def test_hosted_source_offsets_cross_the_16_bit_boundary(self):
        alias = (b"typedef long edge_alias;\n"
                 b"long program_main(void) { edge_alias value = 7; return value; }\n")
        for offset in (65535, 65536):
            with self.subTest(alias_offset=offset):
                source = self.source_at(f"alias-{offset}.c", alias, b"edge_alias", offset)
                built = self.build(source)
                self.assertEqual(built.returncode, 0, built.stderr.decode())
                self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000007\n"))

        names = (b"typedef long far_alias;\n"
                 b"struct far_record { far_alias far_field; };\n"
                 b"static struct far_record far_object;\n"
                 b"enum far_enum { far_zero, far_one };\n"
                 b"long far_helper(struct far_record *far_parameter) {\n"
                 b"    far_alias far_local = far_parameter->far_field;\n"
                 b"    return far_local + far_one;\n}\n"
                 b"long program_main(void) { return far_helper(&far_object); }\n")
        source = self.source_at("wide-offsets.c", names, b"far_alias", 70000)
        built = self.build(source)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000001\n"))

    def test_private_checkout_metacharacters_and_hostile_include_paths(self):
        checkout = self.work / "checkout-'\"$\\\t"
        compiler = checkout / "compiler"
        copytree(HERE, compiler, ignore=lambda _directory, names: {
            name for name in names if name == "__pycache__"
        })
        adapter = checkout / "experiments" / "ld" / "bootstrap_host.c"
        adapter.parent.mkdir(parents=True)
        copy2(HERE.parent / "experiments" / "ld" / "bootstrap_host.c", adapter)
        script = compiler / "linux.py"
        source = compiler / "witness.c"
        self.exe = self.work / "metachar-program"

        def build(environment=None):
            return subprocess.run([sys.executable, "-B", script, "-o", self.exe, source],
                                  capture_output=True, timeout=60, env=environment)

        built = build()
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000100000001\n"))
        saved = self.exe.read_bytes()

        missing = compiler / "full" / "tokens.inc"
        missing.unlink()
        fallback = self.work / "ambient" / "full" / "tokens.inc"
        fallback.parent.mkdir(parents=True)
        copy2(HERE / "full" / "tokens.inc", fallback)
        hostile = os.environ.copy()
        for variable in ("CPATH", "C_INCLUDE_PATH", "CPLUS_INCLUDE_PATH", "OBJC_INCLUDE_PATH"):
            hostile[variable] = str(fallback.parent.parent)
        hostile["CCC_OVERRIDE_OPTIONS"] = f"+-isystem +{fallback.parent.parent}"

        refused = build(hostile)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn(b"full/tokens.inc", refused.stderr)
        self.assertEqual(self.exe.read_bytes(), saved)
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000100000001\n"))

        copy2(HERE / "full" / "tokens.inc", missing)
        (fallback.parent.parent / "assert.h").write_text(
            "#error ambient include path reached compiler bootstrap\n", encoding="ascii")
        retried = build(hostile)
        self.assertEqual(retried.returncode, 0, retried.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000100000001\n"))
        evidence = Path(retried.stdout.decode().strip())
        report = json.loads((evidence / "report.json").read_text())
        self.assertEqual(report["compiler_environment"]["unset"],
                         ["CPATH", "C_INCLUDE_PATH", "CPLUS_INCLUDE_PATH",
                          "OBJC_INCLUDE_PATH", "CCC_OVERRIDE_OPTIONS"])
        support = {Path(path) for path in report["support_sources"]}
        self.assertIn((compiler / "cc.c").resolve(), support)
        self.assertIn((compiler / "linux_cc.c").resolve(), support)
        self.assertIn((compiler / "full" / "preprocessor.inc").resolve(), support)
        dependencies = (evidence / "compiler.sources").read_bytes()
        self.assertIn(b"cc.o: cc.c", dependencies)
        self.assertNotIn(str(checkout).encode(), dependencies)
        names = dependencies.replace(b"\\\n", b" ").partition(b":")[2].split()
        self.assertEqual(len(names), len(set(names)))
        self.assertIn(b"full/preprocessor.inc", names)
        self.assertIn(b"host_limits.h", names)
        discovery = next(stage for stage in report["stages"]
                         if stage["stage"] == "identify compiler sources")
        self.assertIn("-M", discovery["argv"])
        self.assertNotIn("-MM", discovery["argv"])
        for stage_name in ("identify compiler sources", "bootstrap", "runtime"):
            stage = next(row for row in report["stages"] if row["stage"] == stage_name)
            self.assertIn("--no-default-config", stage["argv"])

    def test_clang_identification_ignores_private_default_config(self):
        system_clang = Path(which(os.environ.get("CLANG", "clang"))).resolve()
        clean = subprocess.run([system_clang, "--no-default-config", "--version"],
                               capture_output=True, check=True)
        target = next(line for line in clean.stdout.splitlines() if line.startswith(b"Target: "))
        triple = target.removeprefix(b"Target: ").decode()

        private = self.work / "private-clang"
        private.mkdir()
        clang = private / "clang"
        clang.write_text(f"#!/bin/sh\nexec {system_clang} --config-user-dir={private} \"$@\"\n",
                         encoding="ascii")
        clang.chmod(0o755)
        config = private / f"{triple}-clang.cfg"
        config.write_text("--target=aarch64-unknown-linux-gnu\n", encoding="ascii")
        hostile = os.environ.copy()
        configured = subprocess.run([clang, "--version"], capture_output=True, check=True,
                                    env=hostile)
        self.assertIn(b"Target: aarch64-unknown-linux-gnu\n", configured.stdout)
        self.assertIn(str(config).encode(), configured.stdout)

        hostile["CCC_OVERRIDE_OPTIONS"] = "+--target=powerpc64-unknown-linux-gnu"
        built = self.build(HERE / "witness.c", options=("--clang", clang), environment=hostile)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        evidence = Path(built.stdout.decode().strip())
        version = (evidence / "clang.version").read_bytes()
        self.assertIn(target + b"\n", version)
        self.assertNotIn(b"Configuration file:", version)
        report = json.loads((evidence / "report.json").read_text())
        identified = next(stage for stage in report["stages"] if stage["stage"] == "identify clang")
        self.assertEqual(identified["argv"], [str(clang), "--no-default-config", "--version"])
        for tool in ("as", "ld", "objcopy"):
            identified = next(stage for stage in report["stages"]
                              if stage["stage"] == f"identify {tool}")
            self.assertEqual(identified["argv"], [report["tools"][tool]["path"], "--version"])
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000100000001\n"))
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
        refused = self.counted(malformed_data)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn(b"byte %d - expected identifier\r\n" % malformed_data.index(b";"),
                      refused.stderr)
        self.assertEqual(self.exe.read_bytes(), saved)
        self.assertEqual(self.run_program(), (0, b"", b"", b"00000000ffffffff\n"))

        overflow_data = b"long program_main(void) { return 4294967296u; }\n"
        refused = self.counted(overflow_data)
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
            (malformed, (), f"{malformed}:1 - expected identifier\r\n".encode(), 0),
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
        headers = translation.pop("headers")
        self.assertEqual(translation,
                         {"source": str(source), "input": "0.source", "compiler": "CC"})
        self.assertEqual(headers, [])
        self.assertEqual(requirements["source_bytes"], len(source.read_bytes()))
        self.assertEqual(requirements["assembly_bytes"], len(translated.stdout))
        self.assertEqual(requirements["workspace_bytes"],
                         requirements["source_bytes"] + requirements["assembly_bytes"])
        self.assertEqual(requirements["peak_nodes"], 2)
        self.assertEqual(requirements["assembly_bytes"], 186)
        self.assertEqual(requirements["workspace_bytes"], 354)
        self.assertEqual(requirements["objects"], 2)
        self.assertEqual(requirements["functions"], 1)
        for label, path in (("CC", compiler), ("0.source", source), ("image", self.exe)):
            contents = path.read_bytes()
            self.assertEqual(report["artifacts"][label],
                             {"bytes": len(contents), "sha256": hashlib.sha256(contents).hexdigest()})
        self.assertEqual(set(report["tools"]), {"clang", "as", "ld", "objcopy"})
        stages = {stage["stage"]: stage for stage in report["stages"]}
        self.assertEqual(stages["identify clang"]["argv"],
                         [report["tools"]["clang"]["path"], host.NO_DEFAULT_CONFIG, "--version"])
        for tool in ("as", "ld", "objcopy"):
            self.assertEqual(stages[f"identify {tool}"]["argv"],
                             [report["tools"][tool]["path"], "--version"])
        for stage in ("bootstrap", "runtime", "link"):
            self.assertEqual(stages[stage]["argv"][1], host.NO_DEFAULT_CONFIG)
        self.assertEqual(stages["translate 0"]["argv"],
                         [str(compiler), "32768", "8192", "--source", str(source),
                          "--snapshot", str(evidence / "0.source"), "--header-evidence",
                          str(evidence / "0.headers"), "--protect-output", str(self.exe)])
        self.assertEqual(stages["translate 0"]["returncode"], 0)
        self.assertEqual(stages["combine"]["argv"][1], "-r")
        self.assertEqual(stages["localize"]["argv"][1], "--keep-global-symbol=program_main")
        self.assertGreater(stages["translate 0"]["elapsed_ns"], 0)
        self.assertEqual(stages["publish"]["returncode"], 0)
        self.assertNotIn("report.json", report["artifacts"])


if __name__ == "__main__":
    unittest.main()
