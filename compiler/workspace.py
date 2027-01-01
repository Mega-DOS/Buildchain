"""compiler/workspace.py | Generated file inventories for host and Q35.

The return value counts bytes across directories. Independent expectations
use the arithmetic series, never the compiler's output. See README.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
import re

SPACE = 40960
TARGET = 8192
FILES = 12
FIRST = 100000
STEP = 4093


def inventory(groups, size=None):
    """Each file contributes a distinct size, including the last directory."""
    units, names = [], []
    for group in range(groups):
        name = b"directory_%02d" % group
        names.append(name)
        units.append(b"static long %s(void) {\n    long total_bytes_in_directory = 0;\n" % name)
        for i in range(group * FILES, (group + 1) * FILES):
            units.append(b"    total_bytes_in_directory = total_bytes_in_directory + %d;\n"
                         % (FIRST + STEP * i))
        units.append(b"    return total_bytes_in_directory;\n}\n\n")
    units.append(b"long program_main(void) {\n    return "
                 + b" + ".join(name + b"()" for name in names) + b";\n}")
    source = b"".join(units)
    if size is not None:
        # Move real tokens, including the final closing brace at size - 1.
        if len(source) > size:
            raise ValueError("Inventory does not fit")
        source = source.rjust(size)
    return source


def answer(groups):
    count = groups * FILES
    return count * (2 * FIRST + (count - 1) * STEP) // 2


def cases():
    for size in (TARGET - 1, TARGET, TARGET + 1):
        yield 8, inventory(8, size)
    yield 12, inventory(12)


def late_call(request, caller):
    # Keep the role at byte zero. The skipped CRLF and comment still count.
    return request + b"/*" + b"x" * TARGET + b"*/\r\n" + caller


def graph(groups):
    calls = [b"directory_%02d" % i for i in range(groups)]
    return {**dict.fromkeys(calls, ()), b"program_main": calls}


def check_code(groups, assembly):
    values = [int(n) for n in re.findall(rb"(?m)^ movq \$(\d+), %rax$", assembly)]
    expected = []
    for group in range(groups):
        expected.append(0)
        expected.extend(FIRST + STEP*i for i in range(group*FILES, (group+1)*FILES))
    calls = re.findall(rb"(?m)^ call (\w+)$", assembly)
    if values != expected or calls != graph(groups)[b"program_main"]:
        raise ValueError("Wrong inventory constants or directory calls")


def fit():
    # The twelve-directory program emits 22,882 bytes, regardless of trivia.
    return inventory(12, SPACE - 22882)


def refusals():
    source = inventory(12)
    operand = str(FIRST + STEP * (12*FILES - 1)).encode()
    at = source.rindex(operand)
    yield "literal", source.replace(operand, b"4294967296"), at, "literal overflow"
    at = source.rindex(b"directory_11()")
    yield "lookup", source.replace(b"directory_11()", b"directory_12()"), at, "unknown name"
    yield "brace", inventory(8, TARGET + 1)[:-1] + b";", TARGET, "unexpected token"
    yield "over", fit() + b" ", len(fit()) + 1, "workspace full"
    yield "input", source.ljust(SPACE + 1), SPACE, "workspace full"
