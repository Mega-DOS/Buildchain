"""Generate the live call graph used for the compiler-sized Linux run.

The values form one arithmetic series.  The answer therefore comes from
the series, not from production CC's output.  Every generated definition is
reachable from program_main. The exact-fit run changes the hosted backing
limit; it does not pad or split this translation.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
import argparse
from functools import lru_cache
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import linux


HOST_SPACE = linux.HOST_WORKSPACE
HOST_OUTPUT = linux.HOST_ASSEMBLY_LIMIT
HOST_LOG = linux.HOST_DIAGNOSTIC_LIMIT
# The reviewed Stage 0 compiler measurements in README.md.  A deliberate
# compiler-source change must refresh both the reference and this qualification.
COMPILER_FUNCTIONS = 105
COMPILER_ASSEMBLY = 350772
UNITS = 16
GROUPS = 12
VALUES = 12
FIRST = 100000
STEP = 4093
HERE = Path(__file__).resolve().parent


def group_name(index):
    return f"scale_group_{index:03d}".encode()


def unit_name(index):
    return f"scale_unit_{index:02d}".encode()


def unit(index, change=0, overflow=False):
    """Return one group of definitions in the compiler-sized translation."""
    if not 0 <= index < UNITS or change not in (0, 1):
        raise ValueError("invalid scale unit")
    pieces = []
    first_group = index * GROUPS
    for group in range(first_group, first_group + GROUPS):
        pieces.append(b"static long " + group_name(group)
                      + b"(void) {\n    long accumulated_directory_bytes = 0;\n")
        for value in range(group * VALUES, (group + 1) * VALUES):
            magnitude = FIRST + STEP * value
            if change and value == UNITS * GROUPS * VALUES - 1:
                magnitude += change
            pieces.append(b"    accumulated_directory_bytes = accumulated_directory_bytes + "
                          + str(magnitude).encode() + b";\n")
        if overflow and group == UNITS * GROUPS - 1:
            pieces.append(b"    accumulated_directory_bytes = "
                          b"accumulated_directory_bytes + 1;\n")
        pieces.append(b"    return accumulated_directory_bytes;\n}\n\n")
    pieces.append(b"long " + unit_name(index) + b"(void) {\n    return "
                  + b" + ".join(group_name(group) + b"()" for group in range(
                      first_group, first_group + GROUPS)) + b";\n}\n")
    return b"".join(pieces)


def entry():
    return (b"long program_main(void) {\n    return "
            + b" + ".join(unit_name(index) + b"()" for index in range(UNITS))
            + b";\n}\n")


def translation(change=0, overflow=False):
    return (b"#pragma megados role program\n"
            + b"".join(unit(index, change, overflow) for index in range(UNITS))
            + entry())


def output_aliases_generated_source(directory, output):
    """Reject every spelling and inode alias before either path is changed."""
    generated = (Path(directory) / "scale.c").absolute()
    output = Path(output).absolute()
    if generated.resolve(strict=False) == output.resolve(strict=False):
        return True
    try:
        return generated.samefile(output)
    except FileNotFoundError:
        return False


def write_sources(directory, change=0, output=None):
    directory = Path(directory)
    if output is not None and output_aliases_generated_source(directory, output):
        raise ValueError(f"output aliases generated source: {directory / 'scale.c'}")
    contents = translation(change)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "scale.c"
    with TemporaryDirectory(prefix=".scale.", dir=directory) as staging:
        pending = Path(staging) / path.name
        if pending.write_bytes(contents) != len(contents) or pending.read_bytes() != contents:
            raise OSError(f"incomplete staged source: {pending}")
        pending.replace(path)
    return [path]


def answer(change=0):
    count = UNITS * GROUPS * VALUES
    return count * (2 * FIRST + (count - 1) * STEP) // 2 + change


def function_count():
    return UNITS * (GROUPS + 1) + 1


def generated_stack_bytes(assembly):
    """Measure generated fixed frames, excluding the Clang Linux runtime."""
    import re

    pattern = rb"(?m)^(\w+):\n pushq %rbp\n movq %rsp, %rbp\n subq \$(\d+), %rsp\n"
    frames, calls = {}, {}
    starts = list(re.finditer(pattern, assembly))
    for i, match in enumerate(starts):
        end = starts[i + 1].start() if i + 1 < len(starts) else len(assembly)
        name = match[1]
        if name in frames:
            raise ValueError(f"repeated scale function {name.decode()}")
        frames[name] = 16 + int(match[2])
        calls[name] = set(re.findall(rb"(?m)^ call (\w+)$",
                                     assembly[match.end():end]))
    if len(frames) != function_count() or b"program_main" not in frames:
        raise ValueError("incomplete scale call graph")
    if set().union(*calls.values()) - frames.keys():
        raise ValueError("external call in scale graph")

    reached = set()

    def visit(name, active=()):
        if name in active:
            raise ValueError("recursive scale call graph")
        if name in reached:
            return
        reached.add(name)
        for target in calls[name]:
            visit(target, active + (name,))

    visit(b"program_main")
    if reached != frames.keys():
        raise ValueError("unreachable function in scale graph")

    @lru_cache(None)
    def peak(name):
        return frames[name] + max((peak(target) for target in calls[name]), default=0)

    return peak(b"program_main")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--change", type=int, choices=(0, 1), default=0)
    parser.add_argument("--clang", default="clang")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        paths = write_sources(args.directory, args.change, args.output)
    except (OSError, ValueError) as exc:
        print(f"scale.py: {exc}", file=sys.stderr)
        return 1
    print(*(str(path) for path in paths), sep="\n", flush=True)
    if args.output:
        command = [sys.executable, "-B", HERE / "linux.py", "--clang", args.clang,
                   "--workspace-limit", str(HOST_SPACE),
                   "--assembly-limit", str(HOST_OUTPUT),
                   "--diagnostic-limit", str(HOST_LOG),
                   "--function-limit", "256", "--node-limit", "128",
                   "-o", args.output, *paths]
        return subprocess.run(command).returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
