"""Rebuild the cc65 experiment and exercise its publication boundary.

The Q35 integration belongs to Core #71. See README.md for the exact inputs.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
import json
import os
from pathlib import Path
from struct import pack_into, unpack_from
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import build


class BuildTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)

    def test_repeat(self):
        first, record = build.build(self.work)
        second = self.work / "second"
        second.mkdir()
        self.assertEqual((first, record), build.build(second))
        self.assertEqual(sha256(first).hexdigest(), record["sha256"])
        self.assertEqual(len(first), record["bytes"])
        self.assertEqual(record["source_sha256"], sha256(build.SOURCE.read_bytes()).hexdigest())
        self.assertEqual(record["file"], "CC.EXE")
        self.assertEqual(first[:2], b"MZ")
        self.assertEqual(unpack_from("<I", first, 60)[0], 0xc0)
        self.assertEqual(first[0xa0:0xa8], b"Mega-DOS")
        self.assertEqual(unpack_from("<H", first, 0xc0+24+68)[0], 0x444d)
        self.assertEqual(unpack_from("<QQ", first, 0xc0+24+72), (262144, 262144))

    def test_wrong_link(self):
        build.build(self.work)
        linked = (self.work / "cc.linked").read_bytes()
        opt = unpack_from("<I", linked, 60)[0] + 24
        table = opt + 240
        for label, offset, value in (
            ("moved entry", opt+16, 8192),
            ("stack mismatch", opt+72, 4096),
            ("data directory", opt+112, 1),
            ("writable code", table+36, 0xe0000020),
            ("overlapping constants", table+40+12, 4096),
        ):
            with self.subTest(label):
                wrong = bytearray(linked)
                pack_into("<I", wrong, offset, value)
                with self.assertRaises(ValueError):
                    build.image(wrong)
        with self.assertRaises(ValueError):
            build.image(linked + b"extra")

    def test_failed_link_preserves_published_files(self):
        # Exercise the real publisher with its output redirected to a private directory.
        build.publish(self.work)
        files = [self.work / name for name in ("CC.EXE", "manifest.json")]
        before = [file.read_bytes() for file in files]
        self.assertEqual(sha256(before[0]).hexdigest(), json.loads(before[1])["sha256"])
        missing = str(self.work / "absent-linker")
        with patch.dict(os.environ, LLD_LINK=missing), self.assertRaises(FileNotFoundError) as error:
            build.publish(self.work)
        self.assertEqual(error.exception.filename, missing)
        self.assertEqual(before, [file.read_bytes() for file in files])


if __name__ == "__main__":
    unittest.main(verbosity=2)
