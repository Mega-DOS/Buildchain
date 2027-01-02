"""Cross-build the compiler-capacity linker as a distinct guest seed.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "experiments"))
import guest_tool
from guest_tool import seed


SOURCE = ROOT / "experiments/ld/ld.c"
OUTPUT = seed.ROOT / ".build/compiler-ld"
FILENAME = "COMPILER-LD.EXE"
DEFINITIONS = (
    "-DLD_LIMIT=262144", "-DLD_BSS_LIMIT=8388608",
    "-DLD_SYMBOLS=4096", "-DLD_SITES=8192")
PROFILE = {
    "name": "production-compiler", "input_bytes": 262144,
    "initialized_bytes": 262144, "bss_bytes": 8388608,
    "symbols": 4096, "relocations": 8192,
}


def build(work):
    return guest_tool.build(work, SOURCE, definitions=DEFINITIONS,
                            filename=FILENAME, profile=PROFILE, experiment="compiler-ld")


def publish(output=OUTPUT):
    guest_tool.publish(output, FILENAME, build)


if __name__ == "__main__":
    publish()
