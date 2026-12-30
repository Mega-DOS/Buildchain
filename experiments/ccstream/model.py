"""experiments/ccstream/model.py | Exercise emitted text with synthetic launch records.

Model only the source forms CC emits in these tests. This lets an Arm host
vary handles, record errors and trap results. Core #75 runs actual x86 code.
See README.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from struct import pack, unpack_from

# Deliberately shuffled roles and handles outside Core's normal range.
INPUT, OUTPUT, LOG = 0xfedcba98, 59, 42
GRANTS = ((3, LOG, 2, 0x80100), (1, INPUT, 1, 0x10100), (2, OUTPUT, 2, 0x80100))


def launch(grants=GRANTS):
    header = pack("<4sHHIIQQIIQ", b"MDLP", 1, 48, 48+16*len(grants), 0,
                  0, 0, len(grants), 0, 0)
    return header + b"".join(pack("<4I", *grant) for grant in grants)


def run(assembly, source=b"", record=launch(), capacity=65536, log_capacity=512,
        fault=None, call_trace=None):
    """Interpret the generated AT&T subset, returning exit, output and diagnostics."""
    labels, code = {}, []
    for line in assembly.decode().splitlines():
        if line.endswith(":"):
            labels[line[:-1]] = len(code)
        elif line.startswith(" "):
            code.append(line.replace(",", "").split())

    # Keep the read-only record and stack disjoint. Every instruction that
    # touches the record must read exactly one in-bounds 32-bit field.
    top, base = 0x8000, 0x1000
    r = {"%rsp": top-8, "%rbp": 77, "%rbx": 99, "%rdi": base, "%rsi": len(record)}
    stack = {top-8: -1}
    data = iter(source)
    output, log = bytearray(), bytearray()

    def trap():
        handle, value = r["%rcx"], r["%rdx"]
        assert r["%r8"] == 1
        if fault and fault[0] == handle:
            r["%rax"], r["%r8"] = fault[1:]
        elif handle == INPUT:
            assert r["%rax"] == 3 and value == 0
            byte = next(data, None)
            r["%rdx"] = byte or 0
            r["%rax"], r["%r8"] = (3, 0) if byte is None else (0, 1)
        else:
            assert r["%rax"] == 2 and handle in (OUTPUT, LOG)
            dest, limit = (output, capacity) if handle == OUTPUT else (log, log_capacity)
            if len(dest) == limit:
                r["%rax"], r["%r8"] = 2, 0
            else:
                dest.append(value)
                r["%rax"], r["%r8"] = 0, 1

    def address(arg):
        offset, reg = arg[:-1].split("(")
        return r[reg] + int(offset or 0)

    def read(arg):
        if arg.startswith("$"):
            return int(arg[1:])
        return r[arg] if arg.startswith("%") else stack[address(arg)]

    def push(value):
        r["%rsp"] -= 8
        stack[r["%rsp"]] = value

    def pop():
        r["%rsp"] += 8
        return stack.pop(r["%rsp"]-8)

    pc = labels["program_main"]
    mask = (1 << 64)-1
    # Our model inputs stay in signed 64-bit range. Unsigned branches
    # explicitly compare the corresponding bit patterns.
    for _ in range(100000):
        op, *args = code[pc]
        pc += 1
        if op == "movq":
            src, dst = args
            if dst.startswith("%"):
                r[dst] = read(src)
            else:
                assert r["%rsp"] <= address(dst) < top
                stack[address(dst)] = read(src)
        elif op == "movl":
            wide = {"%eax": "%rax", "%ecx": "%rcx", "%edx": "%rdx",
                    "%ebx": "%rbx", "%esp": "%rsp", "%ebp": "%rbp",
                    "%esi": "%rsi", "%edi": "%rdi"}
            if args[0].startswith("%"):
                r[wide[args[1]]] = r[wide[args[0]]] & 0xffffffff
            else:
                index = address(args[0])-base
                assert 0 <= index <= len(record)-4
                r[wide[args[1]]] = unpack_from("<I", record, index)[0]
        elif op in ("cmpq", "testq"):
            right, left = map(read, args)
            if op == "testq":
                left, right = left & right, 0
        elif op in ("addq", "subq", "imulq"):
            a, b = map(read, args)
            r[args[1]] = {"addq": b+a, "subq": b-a, "imulq": b*a}[op]
        elif op == "andq":
            r[args[1]] &= read(args[0])
        elif op == "divl":
            assert args == ["%ecx"]
            dividend = ((r["%rdx"] & 0xffffffff) << 32) | (r["%rax"] & 0xffffffff)
            quotient, r["%rdx"] = divmod(dividend, r["%rcx"] & 0xffffffff)
            assert quotient <= 0xffffffff
            r["%rax"] = quotient
        elif op in ("shlq", "shrq"):
            count = int(args[0][1:]) if args[0].startswith("$") else r["%rcx"] & 0xff
            value = read(args[1]) & mask
            r[args[1]] = ((value << count) & mask) if op == "shlq" else value >> count
        elif op == "negq":
            r[args[0]] = -read(args[0])
        elif op == "notq":
            r[args[0]] = mask ^ (read(args[0]) & mask)
        elif op in ("setl", "setle", "setg", "sete", "setne"):
            value = int({"setl": left < right, "setle": left <= right,
                         "setg": left > right, "sete": left == right,
                         "setne": left != right}[op])
            r["%rax"] = (r["%rax"] & ~0xff) | value
        elif op == "movzbq":
            assert args[0] == "%al"
            r[args[1]] = r["%rax"] & 0xff
        elif op == "movslq":
            value = r["%rax"] & 0xffffffff
            r[args[1]] = value - (1 << 32) if value & 0x80000000 else value
        elif op == "pushq":
            push(read(args[0]))
        elif op == "popq":
            r[args[0]] = pop()
        elif op == "leave":
            r["%rsp"] = r["%rbp"]
            r["%rbp"] = pop()
        elif op == "call":
            if call_trace is not None:
                call_trace.append((args[0], r["%rsp"] % 16))
            assert r["%rsp"] % 16 == 0, (args[0], r["%rsp"])
            push(pc)
            pc = labels[args[0]]
        elif op == "retq":
            pc = pop()
            if pc == -1:
                assert (r["%rsp"], r["%rbp"], r["%rbx"]) == (top, 77, 99)
                return r["%rax"], bytes(output), bytes(log)
        elif op == "jmp":
            pc = labels[args[0]]
        elif op in ("je", "jne", "jb", "ja"):
            if {"je": left == right, "jne": left != right,
                "jb": left & mask < right & mask, "ja": left & mask > right & mask}[op]:
                pc = labels[args[0]]
        elif op == "int":
            assert args == ["$129"]
            trap()
        else:
            raise AssertionError(op)
    raise AssertionError("step budget exhausted")
