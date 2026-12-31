"""compiler/source_parts.py | Reconstruct the one source stream for Stage 0.

Copy the named bytes in order without separators or preprocessing.
See compiler/README.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
from pathlib import Path
import re
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
PARTS = HERE / "parts"
OUTPUT = HERE.parent / ".build/compiler/cc.c"
# Reviewed compiler/cc.c at 94743ce83a9f0bf731bce2671b33a26fcac2fd4c.
SIZE = 21763
SHA256 = "a9a98e3f03df0e7919e0156c686ba1d3a3947547fda72ec3c63e494470eed7da"


def read_part(path, limit):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected a regular file for {path.name}")
    with path.open("rb") as stream:
        return stream.read(limit + 1)


def source(directory=PARTS):
    """Validate the complete plan before reading any compiler part."""
    order = read_part(directory / "order", 1024)
    if len(order) > 1024:
        raise ValueError("Compiler part list exceeds 1024 bytes")
    parts = {}
    for i, line in enumerate(order.splitlines(keepends=True), 1):
        match = re.fullmatch(rb"([a-z][a-z0-9]*\.inc) ([1-9][0-9]{0,4})\n", line)
        if not match:
            raise ValueError(f"Malformed compiler part at line {i}")
        name = match[1].decode("ascii")
        if name in parts:
            raise ValueError(f"Repeated compiler part {name}")
        parts[name] = int(match[2])
    if sum(parts.values()) != SIZE:
        raise ValueError(f"Expected {SIZE} compiler source bytes")
    # Directory order never controls concatenation. Catch abandoned parts.
    wrong = parts.keys() ^ {p.name for p in directory.glob("*.inc")}
    if wrong:
        raise ValueError(f"Wrong compiler parts: {sorted(wrong)}")

    pieces = []
    for name, size in parts.items():
        data = read_part(directory / name, size)
        if len(data) != size:
            raise ValueError(f"Expected {size} bytes for {name}")
        pieces.append(data)
    result = b"".join(pieces)
    digest = sha256(result).hexdigest()
    if digest != SHA256:
        raise ValueError(f"Unexpected compiler source SHA-256 {digest}")
    return result


def write_source(output, directory=PARTS):
    """Publish only a complete checked stream on the destination filesystem."""
    data = source(directory)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temp:
        pending = Path(temp) / "cc.c"
        if pending.write_bytes(data) != SIZE or pending.read_bytes() != data:
            raise OSError("Incomplete compiler source copy")
        pending.replace(output)


if __name__ == "__main__":
    try:
        write_source(OUTPUT)
    except (ValueError, OSError) as error:
        raise SystemExit(f"Cannot assemble compiler source: {error}") from error
    print(SIZE, SHA256, OUTPUT)
