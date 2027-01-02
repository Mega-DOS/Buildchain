"""Prepare the preprocessing-free compatibility input for Stage 0.

The authoritative source is cc.c and its literal include tree.  The host C
preprocessor used for the initial seed follows that tree; Python only records
and safely publishes its completed output.  Ordinary host and Linux builds do
not use this compatibility path.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""

from hashlib import sha256
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


HERE = Path(__file__).resolve().parent
ENTRY = HERE / "cc.c"
OUTPUT = HERE.parent / ".build/compiler/stage0.c"
INCLUDE_ENVIRONMENT = ("CPATH", "C_INCLUDE_PATH", "CPLUS_INCLUDE_PATH", "OBJC_INCLUDE_PATH")


def source(entry=ENTRY, clang=None):
    """Return the host-preprocessed bytes selected by the ordinary entry."""
    compiler = clang or os.environ.get("CLANG", "clang")
    command = [compiler, "-std=c23", "-E", "-P", "-nostdinc", entry, "-o", "-"]
    environment = os.environ.copy()
    for name in INCLUDE_ENVIRONMENT:
        environment.pop(name, None)
    result = subprocess.run(command, capture_output=True, env=environment)
    if result.returncode:
        message = result.stderr.decode(errors="replace").strip()
        raise ValueError(f"Cannot preprocess compiler entry: {message}")
    data = result.stdout
    if not data or any(byte == 30 or byte == 0 or byte > 126 or
                       (byte < 32 and byte not in (9, 10, 11, 12, 13)) for byte in data):
        raise ValueError("Host preprocessor produced an invalid Stage 0 source byte")
    return data


def write_source(output, entry=ENTRY, clang=None):
    """Publish only one complete host-preprocessed source stream."""
    data = source(entry, clang)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temp:
        pending = Path(temp) / "stage0.c"
        if pending.write_bytes(data) != len(data) or pending.read_bytes() != data:
            raise OSError("Incomplete compiler source copy")
        pending.replace(output)
    return data


if __name__ == "__main__":
    try:
        contents = write_source(OUTPUT)
    except (ValueError, OSError) as error:
        raise SystemExit(error) from error
    print(len(contents), sha256(contents).hexdigest(), OUTPUT)
