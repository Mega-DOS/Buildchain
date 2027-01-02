"""compiler/compiler_stack.py | Check the Stage 0 build of the ordinary compiler.

The frame accounting applies only to the reviewed instruction stream.
See README.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
from functools import lru_cache
from hashlib import sha256
import re
from struct import unpack_from

DEPTH = 24
ENTRY = 0x40001000
EXPRESSION = 0x4000D768
TEXT_BYTES = 73216
STACK_BYTES = 4032
# The two recursion guards, direct transfers and handwritten stream runtime
# below are assumptions about these exact CC instructions. Review changes.
ASSEMBLY = "f9d7dd053c51fea67373833b1297f4eeb4e22ae36070ffd734d1246b7d7b81b1"
IMAGE = "b3e4d5efe6b18533cfa6597cf1a062d6131ac85d68914118608deea45d3d90ae"


def _coff_text_symbols(image, wanted):
    """Read selected global text offsets from one native AMD64 COFF object."""
    if len(image) < 20:
        raise ValueError("Incomplete native COFF")
    machine, sections, _, table, count, optional, _ = unpack_from("<HHIIIHH", image)
    if machine != 0x8664 or not sections or optional:
        raise ValueError("Unexpected native COFF header")
    section_end = 20 + sections * 40
    symbol_end = table + count * 18
    if section_end > len(image) or table < section_end or symbol_end + 4 > len(image):
        raise ValueError("Native COFF symbol bounds")
    text = None
    for i in range(sections):
        row = 20 + i * 40
        if image[row:row+8].rstrip(b"\0") == b".text":
            if text is not None:
                raise ValueError("Repeated native COFF text")
            virtual_size, _, raw_size, raw = unpack_from("<IIII", image, row+8)
            if not raw_size or raw > len(image) or raw_size > len(image) - raw:
                raise ValueError("Native COFF text bounds")
            limits = tuple(size for size in (virtual_size, raw_size) if size)
            text = (i + 1, limits)
    strings, = unpack_from("<I", image, symbol_end)
    if text is None or strings < 4 or symbol_end + strings > len(image):
        raise ValueError("Native COFF string bounds")

    found = {}
    i = 0
    while i < count:
        row = table + i * 18
        if row + 18 > symbol_end:
            raise ValueError("Native COFF symbol row bounds")
        auxiliaries = image[row+17]
        if auxiliaries > count - i - 1 or row + (auxiliaries + 1) * 18 > symbol_end:
            raise ValueError("Native COFF auxiliary bounds")
        raw = image[row:row+8]
        if raw[:4] == b"\0\0\0\0":
            offset, = unpack_from("<I", raw, 4)
            if offset < 4 or offset >= strings:
                raise ValueError("Native COFF symbol name bounds")
            end = image.find(b"\0", symbol_end + offset, symbol_end + strings)
            if end < 0:
                raise ValueError("Unterminated native COFF symbol")
            name = image[symbol_end+offset:end]
        else:
            name = raw.rstrip(b"\0")
        value, section, _, storage, _ = unpack_from("<IhHBB", image, row+8)
        if name in wanted:
            text_section, limits = text
            if any(value >= size for size in limits):
                raise ValueError("Native COFF code symbol bounds")
            if name in found or section != text_section or storage != 2 or auxiliaries:
                raise ValueError("Unexpected native COFF code symbol")
            found[name] = value
        i += auxiliaries + 1
    if found.keys() != set(wanted):
        raise ValueError("Missing native COFF code symbol")
    return found


def runtime_symbol_address(obj, image, target, entry):
    """Map a marked COFF symbol through native LD's reviewed PE entry stub."""
    symbols = _coff_text_symbols(obj, (target, entry))
    if len(image) < 64 or image[:2] != b"MZ":
        raise ValueError("Unexpected linked PE")
    pe, = unpack_from("<I", image, 60)
    if pe + 24 > len(image) or image[pe:pe+4] != b"PE\0\0":
        raise ValueError("Unexpected linked PE header")
    machine, sections, _, _, _, optional, _ = unpack_from("<HHIIIHH", image, pe+4)
    opt = pe + 24
    if machine != 0x8664 or optional < 32 or opt + optional > len(image):
        raise ValueError("Unexpected linked PE target")
    magic, = unpack_from("<H", image, opt)
    entry_rva, = unpack_from("<I", image, opt+16)
    image_base, = unpack_from("<Q", image, opt+24)
    text = None
    for i in range(sections):
        row = opt + optional + i * 40
        if row + 40 > len(image):
            raise ValueError("Linked PE section bounds")
        if image[row:row+8].rstrip(b"\0") == b".text":
            if text is not None:
                raise ValueError("Repeated linked PE text")
            virtual_size, virtual, raw_size, raw = unpack_from("<IIII", image, row+8)
            text = (virtual_size, virtual, raw_size, raw)
    if magic != 0x20b or text is None:
        raise ValueError("Missing linked PE text")
    virtual_size, virtual, raw_size, raw = text
    if not virtual <= entry_rva < virtual + virtual_size:
        raise ValueError("Linked PE entry outside text")
    at = raw + entry_rva - virtual
    stub = b"\xcd\x80\x0f\x0b\xcc\xcc\xcc"
    if at + 12 > len(image) or at + 12 > raw + raw_size or image[at] != 0xe8 or \
            image[at+5:at+12] != stub:
        raise ValueError("Unexpected linked PE entry stub")
    displacement, = unpack_from("<i", image, at+1)
    entry_address = image_base + entry_rva + 5 + displacement
    object_base = entry_address - symbols[entry]
    if object_base != image_base + virtual + 12:
        raise ValueError("Linked PE object placement disagrees with entry CALL")
    return entry_address + symbols[target] - symbols[entry]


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
