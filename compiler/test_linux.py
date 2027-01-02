"""Run native AMD64 Linux programs through production CC.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
import hashlib
import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from shutil import copy2, copytree, which

import host


HERE = Path(__file__).resolve().parent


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
        subprocess.run(host.command(os.environ.get("CLANG", "clang"), compiler), check=True,
                       env=host.clang_environment())
        return compiler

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
        # The second source would fit before early's assembly occupies space.
        assembly_before_header = assembly.index(b" retq\n") + len(b" retq\n")
        overflow_during_read = len(assembly) - assembly_before_header + 1
        for extra, line in ((1, 4), (overflow_during_read, 2)):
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
        for index in range(9):
            contents = (f'#include "depth-{index + 1}.h"\n'.encode() if index < 8
                        else b"/* not reached */\n")
            depth.append(self.source(f"depth-{index}.h", contents))
        excessive = subprocess.run(command, capture_output=True, timeout=10)
        self.assertEqual(excessive.returncode, 1)
        self.assertEqual(excessive.stderr, f"{depth[6]}:1 - header limit\r\n".encode())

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
        overflow = self.source("overflow.c", b"\n" * 40960 + b" ")
        cases = (
            (missing, (), f"{missing}:1 - missing source\r\n".encode()),
            (directory, (), f"{directory}:1 - read failed\r\n".encode()),
            (root, ("--snapshot", snapshot), f"{root}:1 - source snapshot failed\r\n".encode()),
            (overflow, (), f"{overflow}:40961 - workspace full\r\n".encode()),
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
        part = compiler_root / "parts" / "tokens.inc"
        missing = part.with_suffix(".missing")
        fallback = private_root / "outside" / "parts"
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

        missing = compiler / "parts" / "tokens.inc"
        missing.unlink()
        fallback = self.work / "ambient" / "parts" / "tokens.inc"
        fallback.parent.mkdir(parents=True)
        copy2(HERE / "parts" / "tokens.inc", fallback)
        hostile = os.environ.copy()
        for variable in ("CPATH", "C_INCLUDE_PATH", "CPLUS_INCLUDE_PATH", "OBJC_INCLUDE_PATH"):
            hostile[variable] = str(fallback.parent.parent)
        hostile["CCC_OVERRIDE_OPTIONS"] = f"+-isystem +{fallback.parent.parent}"

        refused = build(hostile)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn(b"parts/tokens.inc", refused.stderr)
        self.assertEqual(self.exe.read_bytes(), saved)
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000100000001\n"))

        copy2(HERE / "parts" / "tokens.inc", missing)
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
        self.assertIn((compiler / "parts" / "preprocessor.inc").resolve(), support)
        dependencies = (evidence / "compiler.sources").read_bytes()
        self.assertIn(b"cc.o: cc.c", dependencies)
        self.assertNotIn(str(checkout).encode(), dependencies)
        names = dependencies.replace(b"\\\n", b" ").partition(b":")[2].split()
        self.assertEqual(len(names), len(set(names)))
        self.assertIn(b"parts/preprocessor.inc", names)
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
        self.assertEqual(translation, {
            "source": str(source), "input": "0.source", "compiler": "CC",
            "headers": [],
            "requirements": {"source_bytes": 168, "assembly_bytes": 186,
                             "workspace_bytes": 354, "peak_nodes": 2, "functions": 1},
        })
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
