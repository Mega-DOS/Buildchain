"""Cross-build the compiler-capacity assembler as a distinct guest seed.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "experiments"))
import guest_tool
from guest_tool import seed


SOURCE = ROOT / "experiments/as/as.c"
OUTPUT = seed.ROOT / ".build/compiler-as"
FILENAME = "COMPILER-AS.EXE"
DEFINITIONS = (
    "-DAS_SOURCE_SPACE=1048576", "-DAS_OBJECT_SPACE=262144",
    "-DAS_BSS_LIMIT=8388608", "-DAS_SYMBOLS=4096", "-DAS_FIXUPS=8192")
PROFILE = {
    "name": "production-compiler", "source_bytes": 1048576,
    "initialized_bytes": 262144, "bss_bytes": 8388608,
    "symbols": 4096, "fixups": 8192,
}


def build(work):
    return guest_tool.build(work, SOURCE, definitions=DEFINITIONS,
                            filename=FILENAME, profile=PROFILE, experiment="compiler-as")


def publish(output=OUTPUT):
    guest_tool.publish(output, FILENAME, build)


if __name__ == "__main__":
    publish()
