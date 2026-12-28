"""Cross-build the Stage 0 stream compiler with the archived Core #65 writer.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import guest_tool
from guest_tool import seed

SOURCE = HERE / "cc.c"
OUTPUT = seed.ROOT / ".build" / "ccstream"


def build(work):
    return guest_tool.build(work, SOURCE)


def publish(output=OUTPUT):
    guest_tool.publish(output, "CC.EXE", build)


if __name__ == "__main__":
    publish()
