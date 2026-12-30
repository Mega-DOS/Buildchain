"""Host streams for the three bootstrap comparisons. See ../../README.md.

Run the ordinary tools against one launch record and link the selected
preprocessing-free source against its byte-stream reference instead.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

import build_cc as builder


ARENA = 496 * 1024
RESERVES = {"seed": 16 * 1024, "replacement": 24 * 1024}
# Maximum assembly, object and executable bytes for each complete tool.
DESTINATIONS = {
    "cc": (448*1024, 128*1024, 96*1024),
    "as": (256*1024, 128*1024, 64*1024),
    "ld": (128*1024, 32*1024, 32*1024),
}


def check_arena(source, assembly, log, chain):
    used = len(source) + len(assembly)
    if log != f"arena={used} stack_sample=0\r\n".encode():
        raise AssertionError(f"{chain} expected {used} arena bytes, got {log!r}")
    free = ARENA - used
    if free < RESERVES[chain]:
        raise AssertionError(f"{chain} CC has {free} bytes free, needs {RESERVES[chain]} in reserve")
    return free


class BootstrapTools(unittest.TestCase):
    source: Path

    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.work = Path(folder.name)
        flags = [builder.seed.PORT.cpu.compiler()[0], "-std=c23", "-Wall", "-Wextra",
                 "-Werror", "-O2", "-iquote", builder.seed.CORE / builder.seed.ENTRY.parent]
        cls.build_tools(flags)

    @classmethod
    def build_tools(cls, flags):
        root = builder.HERE.parent
        host = root / "as/host_streams.c"
        for name, source, runtime in (
            ("cc", builder.SOURCE, host),
            ("as", root / "as/as.c", host),
            ("ld", root / "ld/ld.c", host),
            ("bootstrap", cls.source, root / "ld/bootstrap_host.c"),
        ):
            subprocess.run([*flags, source, runtime, "-o", cls.work / name], check=True)

    def invoke(self, tool, source, capacity, log=4096, status=0, *extra):
        proc = subprocess.run([self.work / tool, str(capacity), str(log), *map(str, extra)],
                              input=source, capture_output=True, timeout=30)
        self.assertEqual(proc.returncode, status, proc.stderr)
        return proc.stdout, proc.stderr
