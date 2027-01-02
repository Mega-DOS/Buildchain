"""Validate and reconstruct the explicit full compiler composition.

Linux selects hosted capacity owners around these common bytes. A full guest
adapter is intentionally deferred to Buildchain #43/#44.
"""

from hashlib import sha256
from pathlib import Path
import re
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
PARTS = HERE / "full"
OUTPUT = HERE.parent / ".build/compiler/full.c"
SIZE = 115079
SHA256 = "3fa9448f234dce3e3149a388af3ba5663386ba23048403dfc68b398701608411"


def read_part(path, limit):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected a regular file for {path.name}")
    with path.open("rb") as stream:
        return stream.read(limit + 1)


def source(directory=PARTS):
    order = read_part(directory / "order", 1024)
    if len(order) > 1024:
        raise ValueError("Full compiler part list exceeds 1024 bytes")
    parts = []
    names = set()
    owned = set()
    for i, line in enumerate(order.splitlines(keepends=True), 1):
        match = re.fullmatch(
            rb"(full|shared) ([a-z][a-z0-9]*\.inc) ([1-9][0-9]{0,4})\n", line)
        if not match:
            raise ValueError(f"Malformed full compiler part at line {i}")
        owner = match[1].decode("ascii")
        name = match[2].decode("ascii")
        if name in names:
            raise ValueError(f"Repeated full compiler part {name}")
        names.add(name)
        if owner == "full":
            owned.add(name)
        parts.append((owner, name, int(match[3])))
    if sum(size for _, _, size in parts) != SIZE:
        raise ValueError(f"Expected {SIZE} full compiler source bytes")
    wrong = owned ^ {p.name for p in directory.glob("*.inc")}
    if wrong:
        raise ValueError(f"Wrong full compiler parts: {sorted(wrong)}")
    pieces = []
    for owner, name, size in parts:
        root = directory if owner == "full" else directory.parent / "parts"
        data = read_part(root / name, size)
        if len(data) != size:
            raise ValueError(f"Expected {size} bytes for full {name}")
        pieces.append(data)
    result = b"".join(pieces)
    digest = sha256(result).hexdigest()
    if digest != SHA256:
        raise ValueError(f"Unexpected full compiler source SHA-256 {digest}")
    return result


def write_source(output=OUTPUT, directory=PARTS):
    data = source(directory)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temp:
        pending = Path(temp) / "full.c"
        if pending.write_bytes(data) != SIZE or pending.read_bytes() != data:
            raise OSError("Incomplete full compiler source copy")
        pending.replace(output)


if __name__ == "__main__":
    try:
        write_source()
    except (ValueError, OSError) as error:
        raise SystemExit(f"Cannot assemble full compiler source: {error}") from error
    print(SIZE, SHA256, OUTPUT)
