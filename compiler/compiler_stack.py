"""compiler/compiler_stack.py | Check the Stage 0 build of the ordinary compiler.

The frame accounting applies only to the reviewed instruction stream.
See README.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
from functools import lru_cache
from hashlib import sha256
import re

DEPTH = 24
ENTRY = 0x40001000
EXPRESSION = 0x4000EA7D
TEXT_BYTES = 74022
# The two recursion guards, direct transfers and handwritten stream runtime
# below are assumptions about these exact CC instructions. Review changes.
ASSEMBLY = "c3df391a056d53cf78066ad8eff5c1b35242043186407a163b390c0921b5cced"
IMAGE = "e3c418b8488536cbd1c25da76f0ce69baa3a7714c39c59f7fc75df3c98a4c55b"


def nested_call(levels):
    # The innermost supported pair literal reaches the static deepest path.
    n = levels - 1
    return (b"struct stack_pair{unsigned first;unsigned second;};"
            b"long f(struct stack_pair);long program_main(void){return "
            + b"("*n + b"f((struct stack_pair){0x1,0x2})" + b")"*n + b";}")


def nested_refusal(levels):
    # Keep the original source and byte-68 limit diagnostic stable.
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


def _entry_state(block):
    """Require the complete AMD64 CPU dump before comparing two CALL samples."""
    # read_trace splits just after RAX=. Validate both records, even if the
    # same field is missing or damaged in both. With CCO=EFLAGS the dump
    # gives the flags explicitly. Only the internal CCD operand may differ.
    q = r"[0-9a-f]{16}"
    d = r"[0-9a-f]{8}"
    segment = rf"[0-9a-f]{{4}} {q} {d} {d}"
    layout = (rf"{q} RBX={q} RCX={q} RDX={q}\n"
              rf"RSI={q} RDI={q} RBP={q} RSP={q}\n"
              rf"R8 ={q} R9 ={q} R10={q} R11={q}\n"
              rf"R12={q} R13={q} R14={q} R15={q}\n"
              rf"RIP={q} RFL={d} \[[D-][O-][S-][Z-][A-][P-][C-]\] "
              r"CPL=3 II=[01] A20=[01] SMM=[01] HLT=[01]\n"
              rf"ES ={segment}\n"
              rf"CS ={segment} DPL=3 CS64 \[[C-][R-][A-]\]\n"
              rf"SS ={segment} DPL=3 DS +\[[E-][W-][A-]\]\n"
              rf"DS ={segment}\nFS ={segment}\nGS ={segment}\n"
              rf"LDT={segment} DPL=[0-3] LDT\nTR ={segment} DPL=[0-3] TSS64-avl\n"
              rf"GDT= +{q} {d}\nIDT= +{q} {d}\n"
              rf"CR0={d} CR2={q} CR3={q} CR4={d}\n"
              rf"DR0={q} DR1={q} DR2={q} DR3={q} ?\nDR6={q} DR7={q}\n"
              rf"CCS={q} CCD=({q}) CCO=EFLAGS\nEFER={q}")
    match = re.fullmatch(layout.encode(), block)
    if not match:
        raise ValueError("Incomplete or malformed compiler entry sample")
    return block[:match.start(1)], block[match.end(1):]


def read_trace(data, top, reserve):
    """Read QEMU CPU records for one run, from LD's CALL through its INT."""
    if not data.startswith(b"RAX=") or not data.endswith(b"\n"):
        raise ValueError("Missing or truncated CPU trace")
    low, count, repeats = top, 0, 0
    first = None
    entries = []
    done = False
    for block in data[4:].split(b"\nRAX="):
        stack = re.findall(rb"\bRSP=([0-9a-f]{16})\b", block)
        code = re.findall(rb"(?m)^RIP=([0-9a-f]{16}) .* CPL=3 ", block)
        if (done or b"RAX=" in block or not re.match(rb"[0-9a-f]{16}\b", block)
                or len(stack) != 1 or len(code) != 1 or block.count(b"RIP=") != 1
                or block.count(b"RSP=") != 1 or block.count(b"EFER=") != 1
                or not re.search(rb"\nEFER=[0-9a-f]{16}$", block)):
            raise ValueError("Expected a complete ring 3 CPU record")
        pc, sp = int(code[0], 16), int(stack[0], 16)
        if not ENTRY <= pc < ENTRY + TEXT_BYTES or not top-reserve <= sp <= top or sp % 8:
            raise ValueError("Compiler PC or stack outside image")
        # Only LD's five-byte CALL and the INT after its return can have
        # the initial RSP. A PC inside the CALL cannot indicate progress.
        if (not count and pc != ENTRY) or ENTRY < pc < ENTRY+5:
            raise ValueError("Wrong compiler entry")
        if (pc in (ENTRY, ENTRY+5)) != (sp == top):
            raise ValueError("Wrong compiler entry or unbalanced return")
        # Once any other PC is seen, even an identical sample at the
        # initial top would be a new entry.
        if not count:
            first = block
        elif pc != ENTRY:
            first = None
        elif first is None or _entry_state(block) != _entry_state(first):
            raise ValueError("Unexpected compiler reentry or changed entry state")
        else:
            repeats += 1
        low = min(low, sp)
        # Count distinct activations in this single nested call.
        if pc == EXPRESSION and (not entries or entries[-1] != top-sp):
            entries.append(top-sp)
        done = pc == ENTRY+5
        count += 1
    if not done or low == top:
        raise ValueError("Incomplete compiler run")
    return dict(samples=count, entry_repeats=repeats, top=top, lowest_rsp=low,
                observed_bytes=top-low, expression_entries=entries)
