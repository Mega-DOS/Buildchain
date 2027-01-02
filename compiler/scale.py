"""Generate the live call graph used for the compiler-sized Linux run.

The values form one arithmetic series.  The answer therefore comes from
the series, not from production CC's output.  Every generated definition is
reachable from program_main; whitespace padding is used only at the measured
workspace boundary.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
import argparse
from functools import lru_cache
from pathlib import Path
import subprocess
import sys


SPACE = 40960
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


def unit(index, change=0):
    """Return one independently translatable unit with twelve live leaves."""
    if not 0 <= index < UNITS or change not in (0, 1):
        raise ValueError("invalid scale unit")
    pieces = [b"#pragma megados role program\n"]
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
        pieces.append(b"    return accumulated_directory_bytes;\n}\n\n")
    pieces.append(b"long " + unit_name(index) + b"(void) {\n    return "
                  + b" + ".join(group_name(group) + b"()" for group in range(
                      first_group, first_group + GROUPS)) + b";\n}\n")
    return b"".join(pieces)


def entry():
    declarations = b"".join(b"long " + unit_name(index) + b"(void);\n"
                            for index in range(UNITS))
    return (b"#pragma megados role program\n" + declarations
            + b"long program_main(void) {\n    return "
            + b" + ".join(unit_name(index) + b"()" for index in range(UNITS))
            + b";\n}\n")


def sources(change=0):
    return [unit(index, change) for index in range(UNITS)] + [entry()]


def write_sources(directory, change=0):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    paths = []
    for index, contents in enumerate(sources(change)):
        path = directory / (f"unit-{index:02d}.c" if index < UNITS else "entry.c")
        path.write_bytes(contents)
        paths.append(path)
    return paths


def answer(change=0):
    count = UNITS * GROUPS * VALUES
    return count * (2 * FIRST + (count - 1) * STEP) // 2 + change


def function_count():
    return UNITS * (GROUPS + 1) + 1


def exact_fit(source, assembly_bytes):
    """Move the real first token so source plus assembly fills SPACE."""
    size = SPACE - assembly_bytes
    if len(source) > size:
        raise ValueError("scale unit does not fit measured workspace")
    request, body = source.split(b"\n", 1)
    return request + b"\n" + body.rjust(size - len(request) - 1)


def static_stack_bytes(assemblies):
    """Measure the longest generated call path from fixed AMD64 frames."""
    import re

    pattern = rb"(?m)^(\w+):\n pushq %rbp\n movq %rsp, %rbp\n subq \$(\d+), %rsp\n"
    frames, calls = {}, {}
    for assembly in assemblies:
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
    paths = write_sources(args.directory, args.change)
    print(*(str(path) for path in paths), sep="\n", flush=True)
    if args.output:
        command = [sys.executable, "-B", HERE / "linux.py", "--clang", args.clang,
                   "-o", args.output, *paths]
        raise SystemExit(subprocess.run(command).returncode)


if __name__ == "__main__":
    main()
