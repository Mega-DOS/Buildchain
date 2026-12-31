"""compiler/test_source_parts.py | Check exact reconstruction and safe retry.

Use private copies for all faults. See compiler/README.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from source_parts import PARTS, SHA256, SIZE, source, write_source


class SourceParts(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.parts = copytree(PARTS, root / "parts")
        self.order = self.parts / "order"
        self.lines = self.order.read_bytes().splitlines(keepends=True)
        self.first = self.parts / self.lines[0].split()[0].decode("ascii")
        self.output = root / "cc.c"
        self.good = source()
        write_source(self.output, self.parts)

    def test_exact_stream(self):
        # Model a native builder appending each input without inserting any
        # line breaks. The release digest stays available in a shallow clone.
        result = bytearray()
        for line in self.lines:
            name, size = line.split()
            data = (self.parts / name.decode("ascii")).read_bytes()
            self.assertEqual(len(data), int(size))
            result.extend(data)
        self.assertEqual(len(result), SIZE)
        self.assertEqual(sha256(result).hexdigest(), SHA256)
        self.assertEqual(result, self.good)
        self.assertEqual(self.output.read_bytes(), result)

    def refused(self, reason):
        before = self.output.stat()
        with self.assertRaisesRegex(ValueError, reason):
            write_source(self.output, self.parts)
        self.assertEqual(self.output.stat().st_ino, before.st_ino)
        self.assertEqual(self.output.read_bytes(), self.good)

    def retry(self):
        write_source(self.output, self.parts)
        self.assertEqual(self.output.read_bytes(), self.good)

    def test_order_and_inventory(self):
        a, b, *rest = self.lines
        for lines, why in (([b, a, *rest], "SHA-256"),
                           ([a, a, *rest], "Repeated"),
                           ([a, *rest], "source bytes"),
                           ([b"../" + a, b, *rest], "Malformed"),
                           ([a.replace(b"\n", b"\r\n"), b, *rest], "Malformed"),
                           ([b"x"*1025], "exceeds")):
            with self.subTest(why=why):
                self.order.write_bytes(b"".join(lines))
                self.refused(why)
                self.order.write_bytes(b"".join(self.lines))
                self.retry()

        missing = self.first.rename(self.parts / "missing")
        self.refused("Wrong compiler parts")
        missing.rename(self.first)
        self.retry()
        extra = self.parts / "extra.inc"
        extra.write_bytes(b"")
        self.refused("Wrong compiler parts")
        extra.rename(self.parts / "unused")
        self.retry()

    def test_wrong_bytes_and_truncated_or_oversized_part(self):
        original = self.first.read_bytes()
        for data, reason in ((original[:-1], "Expected"), (original + b"\n", "Expected"),
                             (b"!" + original[1:], "SHA-256")):
            self.first.write_bytes(data)
            self.refused(reason)
            self.first.write_bytes(original)
            self.retry()

    def test_failed_publication(self):
        with patch.object(Path, "write_bytes", return_value=SIZE-1):
            with self.assertRaisesRegex(OSError, "Incomplete"):
                write_source(self.output, self.parts)
        self.assertEqual(self.output.read_bytes(), self.good)
        self.retry()
        with patch.object(Path, "replace", side_effect=OSError("cannot publish")):
            with self.assertRaisesRegex(OSError, "cannot publish"):
                write_source(self.output, self.parts)
        self.assertEqual(self.output.read_bytes(), self.good)
        self.retry()


if __name__ == "__main__":
    unittest.main()
