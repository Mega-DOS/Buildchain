"""Check the host-preprocessed Stage 0 compatibility source and safe retry.

Use private copies for all faults. See compiler/README.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
import os
import unittest
from unittest.mock import patch

from stage0_source import HERE, source, write_source


class Stage0Source(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.compiler = copytree(HERE, root / "compiler", ignore=lambda _path, names: {
            name for name in names if name in {"__pycache__", ".build"}
        })
        self.entry = self.compiler / "cc.c"
        self.output = root / "stage0.c"
        self.good = source()
        write_source(self.output, self.entry)

    def refused(self, reason):
        before = self.output.stat()
        with self.assertRaisesRegex((ValueError, OSError), reason):
            write_source(self.output, self.entry)
        self.assertEqual(self.output.stat().st_ino, before.st_ino)
        self.assertEqual(self.output.read_bytes(), self.good)

    def retry(self):
        write_source(self.output, self.entry)
        self.assertEqual(self.output.read_bytes(), self.good)

    def test_entry_include_tree_is_the_only_selection_plan(self):
        result = source(self.entry)
        self.assertEqual(self.output.read_bytes(), result)
        self.assertNotIn(b'#include "parts/', result)

        part = self.compiler / "parts" / "translate.inc"
        original = part.read_bytes()
        part.write_bytes(original.replace(b".role program\\n", b".role changed\\n", 1))
        changed = source(self.entry)
        self.assertNotEqual(changed, result)
        self.assertIn(b".role changed", changed)

        unused = self.compiler / "parts" / "unused.inc"
        unused.write_bytes(b"#error not selected\n")
        self.assertEqual(source(self.entry), changed)

    def test_missing_or_rejected_include_keeps_the_published_source(self):
        part = self.compiler / "parts" / "tokens.inc"
        missing = part.with_suffix(".missing")
        part.rename(missing)
        self.refused("Cannot preprocess compiler entry")
        missing.rename(part)
        self.retry()

        original = part.read_bytes()
        part.write_bytes(b"#error rejected private input\n" + original)
        self.refused("Cannot preprocess compiler entry")
        part.write_bytes(original)
        self.retry()

    def test_ambient_include_paths_cannot_supply_a_missing_part(self):
        part = self.compiler / "parts" / "tokens.inc"
        missing = part.with_suffix(".missing")
        fallback = self.output.parent / "outside" / "parts"
        fallback.mkdir(parents=True)
        (fallback / part.name).write_bytes(part.read_bytes())
        part.rename(missing)
        hostile = {
            "CPATH": str(fallback.parent),
            "C_INCLUDE_PATH": str(fallback.parent),
            "CPLUS_INCLUDE_PATH": str(fallback.parent),
            "OBJC_INCLUDE_PATH": str(fallback.parent),
            "CCC_OVERRIDE_OPTIONS": f"+-I{fallback.parent}",
        }
        for variable, value in hostile.items():
            with self.subTest(variable=variable), patch.dict(os.environ, {variable: value}):
                self.refused("Cannot preprocess compiler entry")
        missing.rename(part)
        self.retry()

    def test_failed_publication_keeps_the_previous_source(self):
        with patch.object(Path, "write_bytes", return_value=len(self.good)-1):
            with self.assertRaisesRegex(OSError, "Incomplete"):
                write_source(self.output, self.entry)
        self.assertEqual(self.output.read_bytes(), self.good)
        self.retry()
        with patch.object(Path, "replace", side_effect=OSError("cannot publish")):
            with self.assertRaisesRegex(OSError, "cannot publish"):
                write_source(self.output, self.entry)
        self.assertEqual(self.output.read_bytes(), self.good)
        self.retry()


if __name__ == "__main__":
    unittest.main()
