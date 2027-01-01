"""compiler/charmap_clear.py | Linux AMD64 execution of the clear_grid witness.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
from pathlib import Path
import platform
import subprocess
import sys

HERE = Path(__file__).resolve().parent


def void_return_error(stderr):
    message = "returning 'void' from a function with incompatible result type 'long'"
    return any(line.partition("error:")[2].strip() == message for line in stderr.splitlines())


def check_witness(flags, work):
    if sys.platform != "linux" or platform.machine() != "x86_64":
        print("Skipped clear_grid execution outside Linux AMD64")
        return
    cc = flags[0]
    flags = [*flags, "-fPIE", "-mno-red-zone", "-fno-stack-protector"]
    source = (HERE / "charmap_clear.c").read_text()
    witness = (HERE / "charmap_clear.s").read_text()
    # Only adapt the object metadata for ELF. Keep the AS instructions intact.
    witness = witness.replace(".role program\n.bss", ".bss\n.p2align 3")
    # Expose the actual local target to the ELF entry through a hidden alias.
    witness += "\n.globl clear_target\n.hidden clear_target\n.set clear_target, target\n"
    stack = '\n.section .note.GNU-stack,"",@progbits\n'
    host = HERE / "charmap_clear_host.s"

    def trial(name, body, expected, *, assembly=False):
        folder = work / name
        folder.mkdir()
        caller = folder / ("caller.s" if assembly else "caller.c")
        caller.write_text(body + stack if assembly else body)
        obj = folder / "caller.o"
        subprocess.run([*([cc] if assembly else flags), "-c", caller, "-o", obj], check=True)
        # Use the same witness for all refusals. Rebuild everything for the retry.
        if expected == 73:
            callee = folder / "witness.s"
            callee.write_text(witness + stack)
            for src in (callee, host):
                subprocess.run([cc, "-c", src, "-o", folder / (src.stem + ".o")], check=True)
            providers = folder
        else:
            providers = work / "clear-good"
        objects = [obj, providers / "witness.o", providers / "charmap_clear_host.o"]
        image = folder / "check"
        subprocess.run([cc, "-pie", "-Wl,--wrap=tui_clear", *objects, "-o", image], check=True)
        result = subprocess.run([image])
        if result.returncode != expected:
            raise ValueError(f"{name}: expected {expected}, got {result.returncode}")
        print(f"{name}: status {expected}")
        return [*objects, image]

    original = trial("clear-good", source, 73)
    saved = [path.read_bytes() for path in original]
    call = "tui_clear(s, (struct tui_style){0x123456, 0xabcdef});"
    if source.count(call) != 1:
        raise ValueError("Expected the distinguishing clear_grid call")
    for name, replacement, status in (
            ("missing", "(void)s;", 1),
            ("destination", "struct tui_screen other; (void)s; " + call.replace("(s,", "(&other,"), 2),
            ("halves", call.replace("0x123456, 0xabcdef", "0xabcdef, 0x123456"), 3),
            ("twice", call + "\n    " + call, 7)):
        trial("clear-" + name, source.replace(call, replacement), status)

    # Both filenames contain "void" and both returns conflict with 'long'.
    # Only the first diagnostic identifies a void expression.
    for name, body, expected in (
            ("use-void.c", source.replace(call, "return " + call), True),
            ("unrelated-use-void.c", source.replace("return 73;", "return *s;"), False)):
        invalid = work / name
        invalid.write_text(body)
        failed = subprocess.run([*flags, "-fsyntax-only", invalid], capture_output=True, text=True)
        invalid.with_suffix(".log").write_text(failed.stderr)
        if failed.returncode <= 0 or void_return_error(failed.stderr) != expected:
            raise ValueError(f"Unexpected return diagnostic for {name}: {failed.stderr}")

    # Deliberately broken assembly callers. The leaf never reads the supplied
    # address or uses aligned stack accesses. Only the saved host entry returns
    # to the runtime after a register violation.
    start = ".text\n.globl clear_grid\nclear_grid:\n movabsq $0x00abcdef00123456, %rsi\n"
    invoke = " pushq %rax\n call tui_clear\n popq %rcx\n"
    finish = " movq $73, %rax\n retq\n"
    trial("clear-unaligned", start + " call tui_clear\n" + finish, 4, assembly=True)
    trial("clear-used-rax", start + invoke + " retq\n", 5, assembly=True)
    trial("clear-rbx", start + invoke + " movq $0, %rbx\n" + finish, 6, assembly=True)
    trial("clear-r15", start + invoke + " movq $0, %r15\n" + finish, 8, assembly=True)
    for reg in ("edi", "ebp", "r13d", "r14d", "r15d"):
        narrow = f" movl %{reg}, %{reg}\n"
        trial("clear-narrow-" + reg, start + narrow + invoke + finish,
              2 if reg == "edi" else 8, assembly=True)

    retry = trial("clear-retry", source, 73)
    if any([path.read_bytes() for path in paths] != saved for paths in (original, retry)):
        raise ValueError("Changed clear_grid object or executable")
    print("Linux AMD64 clear_grid identical retry, caller/witness/entry/image bytes",
          *(len(data) for data in saved))
