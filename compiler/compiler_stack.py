"""compiler/compiler_stack.py | Check the Stage 0 build of the ordinary compiler.

The frame accounting applies only to the reviewed instruction stream.
See README.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
from functools import lru_cache
from hashlib import sha256
import re

DEPTH = 24
ENTRY = 0x40001000
EXPRESSION = 0x40007EBB
TEXT_BYTES = 42588
# The two recursion guards, direct transfers and handwritten stream runtime
# below are assumptions about these exact CC instructions. Review changes.
ASSEMBLY = "d7187b199048f394c0b8d5e7d5ac056d0f383bf67ae594841e842355332d08b1"
IMAGE = "1b5a31bf690fd519489596841c068b7add5f4995fa3ac0dfb2cc6ea16069cbc0"


def nested_call(levels):
    # At the innermost level lookup compares two identifiers. Its leaf
    # reaches a lower RSP than the limit diagnostic on a rejected parse.
    n = levels - 1
    return b"long f(void);long program_main(void){return " + b"("*n + b"f()" + b")"*n + b";}"


def fixed_pair(slots):
    """Two fixed frames, including two return addresses and two saved RBPs."""
    return (b".text\n.globl program_main\n"
            b"leaf:\n pushq %rbp\n movq %rsp, %rbp\n subq $0, %rsp\n leave\n retq\n"
            b"program_main:\n pushq %rbp\n movq %rsp, %rbp\n subq $" + str(slots).encode()
            + b", %rsp\n movq %rax, -" + str(slots).encode() + b"(%rbp)\n call leaf\n leave\n retq\n")


def fixed_bound(functions, budget, runtime=None):
    """Account only for the reviewed compiler and the straight-line fixture."""
    pattern = rb"(?m)^(\w+):\n pushq %rbp\n movq %rsp, %rbp\n subq \$(\d+), %rsp\n"
    starts = list(re.finditer(pattern, functions))
    frames, calls = {}, {}
    for i, match in enumerate(starts):
        end = starts[i+1].start() if i+1 < len(starts) else len(functions)
        frames[match[1]] = 16 + int(match[2])  # CALL, saved RBP and slots
        calls[match[1]] = set(re.findall(rb"(?m)^ call (\w+)$", functions[match.end():end]))
    # Runtime entry saves RBX and has three grants in 32 bytes. Each
    # byte-stream stub has only a return address. INT uses a kernel stack.
    for name in re.findall(rb"(?m)^(\w+):$", runtime or b""):
        frames[name] = 8
        calls[name] = set()

    @lru_cache(None)
    def peak(name, depth):
        targets = calls[name]
        if name in (b"expression", b"lower"):
            if depth == DEPTH:
                # The 25th activation can only fail or return immediately.
                targets = {b"fail"}
            depth += 1
        return frames[name] + max((peak(target, depth) for target in targets), default=0)

    bound = 8 + 8 + 32 + peak(b"stream_main", 0) if runtime else peak(b"program_main", 0)
    if bound > budget:
        raise ValueError(f"Compiler needs {bound} bytes, stack budget {budget}")
    return bound


def compiler_bound(assembly, budget):
    """Count simultaneous fixed frames including the frame that detects overflow."""
    if sha256(assembly).hexdigest() != ASSEMBLY:
        raise ValueError("Changed compiler assembly needs stack review")
    functions, runtime = assembly.split(b"\nprogram_main:\n")
    return fixed_bound(functions, budget, runtime)


def read_trace(data, top, reserve):
    """Read QEMU CPU records for one run, from LD's CALL through its INT."""
    if not data.startswith(b"RAX=") or not data.endswith(b"\n"):
        raise ValueError("Missing or truncated CPU trace")
    low, count = top, 0
    entries = []
    done = False
    for block in data[4:].split(b"\nRAX="):
        stack = re.findall(rb"\bRSP=([0-9a-f]{16})\b", block)
        code = re.findall(rb"(?m)^RIP=([0-9a-f]{16}) .* CPL=3 ", block)
        if (done or not re.match(rb"[0-9a-f]{16}\b", block)
                or len(stack) != 1 or len(code) != 1 or block.count(b"RIP=") != 1
                or block.count(b"RSP=") != 1 or block.count(b"EFER=") != 1
                or not re.search(rb"\nEFER=[0-9a-f]{16}$", block)):
            raise ValueError("Expected a complete ring 3 CPU record")
        pc, sp = int(code[0], 16), int(stack[0], 16)
        if not ENTRY <= pc < ENTRY + TEXT_BYTES or not top-reserve <= sp <= top or sp % 8:
            raise ValueError("Compiler PC or stack outside image")
        if (pc == ENTRY) != (count == 0) or pc in (ENTRY, ENTRY+5) and sp != top:
            raise ValueError("Wrong compiler entry or unbalanced return")
        low = min(low, sp)
        # A timer interrupt may resume the same instruction before it
        # executes. Count distinct activations in this single nested call.
        if pc == EXPRESSION and (not entries or entries[-1] != top-sp):
            entries.append(top-sp)
        done = pc == ENTRY+5
        count += 1
    if not done or low == top:
        raise ValueError("Incomplete compiler run")
    return dict(samples=count, top=top, lowest_rsp=low, observed_bytes=top-low,
                expression_entries=entries)
