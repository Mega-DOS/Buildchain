"""Run native AMD64 Linux programs through production CC.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
import stat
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


if __name__ == "__main__":
    unittest.main()
