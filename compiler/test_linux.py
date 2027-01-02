"""Run native AMD64 Linux programs through production CC.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


HERE = Path(__file__).resolve().parent


class LinuxChecks(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.work = Path(workspace.name)
        self.exe = self.work / "program"

    def build(self, *sources, options=()):
        return subprocess.run([sys.executable, "-B", HERE / "linux.py", "-o", self.exe,
                               *options, *sources], capture_output=True, timeout=60)

    def run_program(self, data=b""):
        with tempfile.TemporaryFile() as result:
            fd = result.fileno()
            run = subprocess.run([self.exe, str(fd)], pass_fds=(fd,), input=data,
                                 capture_output=True, timeout=10)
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


if __name__ == "__main__":
    unittest.main()
