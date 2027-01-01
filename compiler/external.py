"""Independent integer call fixtures and native AS object checks.

See compiler/README.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
from pathlib import Path
from struct import pack, unpack_from
import subprocess
from typing import NamedTuple

from workspace import SPACE

REFERENCE = Path(__file__).with_name("reference.S")


class Call(NamedTuple):
    parameter: str
    value: str
    rdi: int
    result: str
    rax: int
    returned: int

    def source(self):
        # A live long crosses the call. The result must survive widening.
        return (f"extern {self.result} reference({self.parameter});\n"
                f"long program_main(void) {{ return 4294967295 + reference({self.value}); }}\n"
                ).encode()

    def callee(self):
        return (f".set HAS_ARG, {int(bool(self.value))}\n.set ARGUMENT, {self.rdi}\n"
                f".set RETURN_BITS, {self.rax}\n" + REFERENCE.read_text())

    def answer(self):
        return 4294967295 + self.returned


# RDI and the mathematical return are independent expectations. High bits
# outside each result width deliberately disagree with the canonical value.
CALLS = {
    "bool": Call("bool", "256", 1, "bool", 0xff00, 0),
    "char": Call("char", "-3", -3, "char", 0x1fe, -2),
    "i8": Call("signed char", "-128", -128, "unsigned char", 0x1ff, 255),
    "u8": Call("unsigned char", "-1", 255, "signed char", 0x80, -128),
    "i16": Call("short", "-32768", -32768, "unsigned short", 0x1ffff, 65535),
    "u16": Call("unsigned short", "-2", 65534, "short", 0x8001, -32767),
    "i32": Call("int", "-2147483648", -2147483648, "unsigned", 0x1ffffffff, 4294967295),
    "u32": Call("unsigned", "-1", 4294967295, "int", 0x80000001, -2147483647),
    "i64": Call("long", "-4294967295", -4294967295, "unsigned long", 1 << 40, 1 << 40),
    "u64": Call("unsigned long", "-2", -2, "long", -(1 << 36), -(1 << 36)),
    "void": Call("void", "", 0, "long", 73, 73),
}


# 63 int literals and 62 additions. Parentheses keep each arm shallow.
TREE = b"+".join([b"(" + b"+".join([b"1"] * 9) + b")"] * 7)


def refusals():
    """Fail after a valid function has already reached private assembly."""
    prefix = b"extern long reference(int);\r\nstatic int prior(void) { return 3; }\r\n"
    main = b"long program_main(void) { return reference("
    for label, declaration in (("argument", b"long reference(unsigned);"),
                               ("return", b"unsigned long reference(int);"),
                               ("arity", b"long reference(void);")):
        source = prefix + declaration + main + b"1); }"
        yield label, source, source.index(b"reference", len(prefix)), "incompatible declaration"
    for label, args, bad, why in (("missing", b"", b")", "too few arguments"),
                                  ("extra", b"1,2", b",", "too many arguments")):
        source = prefix + main + args + b"); }"
        yield label, source, source.index(bad, len(prefix + main)), why
    # 127 rows before the implicit argument conversion. Blame its operand,
    # even with earlier completed functions and a later declaration.
    source = (prefix.replace(b"reference(int)", b"reference(long)") + main
              + b"-(-(" + TREE + b"))); }\r\nint later(void);")
    yield "argument-ir", source, source.index(b"-(-("), "IR limit"


def limits():
    """Each pair differs by one byte of workspace, signature, node or level."""
    caller = CALLS["i32"].source()
    # This exact caller emits 347 bytes. A further input byte crowds out
    # the last assembly byte, well below the separate output ceiling.
    fit = caller.ljust(SPACE - 347)
    yield "workspace full", fit, fit + b" "
    # 17 bodies and the caller cost 32,710 assembly bytes. Each wider
    # decimal immediate adds a byte without changing the IR or call graph.
    dense = b"".join(b"static int f%02d(void){return " % i
                     + b"1+" * (17 if i < 10 else 16) + b"1;}\n" for i in range(17))
    yield ("assembly limit", dense.replace(b"1+", b"11+", 58) + caller,
           dense.replace(b"1+", b"11+", 59) + caller)
    declarations = b"".join(b"int f%d(void);\n" % i for i in range(29))
    yield "function limit", declarations + caller, b"int f29(void);\n" + declarations + caller
    # 63 leaves and 62 additions, one CALL and one return conversion.
    unit = b"int f(int);long program_main(void){return f(%s);}"
    yield "IR limit", unit % TREE, unit % (b"-" + TREE)

    def nested(kind, literal, n):
        return (kind + b" f(" + kind + b");long program_main(void){return "
                + b"f(" * n + literal + b")" * n + b";}")

    # The literal is the deepest parse. Returning int as long adds one
    # more IR level during lowering without deepening the source parse.
    yield "nesting limit", nested(b"long", b"4294967295", 23), nested(b"long", b"4294967295", 24)
    yield "expression depth", nested(b"int", b"1", 22), nested(b"int", b"1", 23)


def inspect_call(obj):
    """Reconstruct the two-symbol COFF envelope around the actual caller."""
    size, = unpack_from("<I", obj, 36)
    code = obj[100:100+size]
    call = b"\xe8\0\0\0\0"
    if code.count(call) != 1:
        raise ValueError("Expected one near call with zero displacement")
    offset = code.index(call) + 1
    # The relocation names symbol 1, an undefined external with value 0.
    # Both long names live in the COFF string table.
    strings = b"program_main\0reference\0"
    expected = (pack("<HHIIIHH", 0x8664, 2, 0, 126+size, 2, 0, 0)
                + pack("<8s8xIII4xH2xI", b".text", size, 100, 116+size, 1, 0x60300020)
                + pack("<8s8xIII4xH2xI", b".mdabi", 16, 100+size, 0, 0, 0x100800)
                + code + b"MD0-SYSV-LP64-NR"
                + pack("<IIH", offset, 1, 4)
                + pack("<II4xH2xBB", 0, 4, 1, 2, 0)
                + pack("<II4xH2xBB", 0, 17, 0, 2, 0)
                + pack("<I", len(strings)+4) + strings)
    if obj != expected:
        raise ValueError("Expected ABI 0 program_main with one REL32 to external reference")
    return offset


def reference_image(folder, code):
    """Host-only control. Give LLD the unchanged AS object and independent assembly."""
    from tools.build.build import linker
    from tools.build.ports import CPUS, check_object, check_program
    from tools.build.program import _image
    from tools.build.x86_native import assemble

    cpu = CPUS["x86_64"]
    caller, callee = folder / "unit.obj", folder / "reference.obj"
    linked = folder / "reference.linked"
    (folder / "reference.s").write_text(code)
    assemble(cpu.compiler()[0], code, callee)
    for obj in (caller, callee):
        check_object(obj, cpu, obj)
    subprocess.run(linker() + ["/entry:start", "/nodefaultlib", "/fixed", "/base:0x40000000",
                               "/subsystem:native", "/timestamp:0", "/stack:16384,16384",
                               "/out:" + str(linked), callee, caller], check=True)
    # As in Core's compiler_output.link_proof, only rewrap one fixed RX
    # section. No data, imports, address changes or additional relocations.
    data = linked.read_bytes()
    pe, = unpack_from("<I", data, 60)
    opt = pe + 24
    section = opt + 240
    size, rva, length, offset = unpack_from("<IIII", data, section + 8)
    if (data[pe:pe+8] != b"PE\0\0\x64\x86\x01\0"
            or unpack_from("<HH", data, pe+20) != (240, 0x23)
            or unpack_from("<H", data, opt)[0] != 0x20b
            or unpack_from("<IIQII", data, opt+16) != (4096, 4096, 0x40000000, 4096, 512)
            or unpack_from("<QQ", data, opt+72) != (16384, 16384)
            or any(data[opt+112:section]) or data[section:section+8] != b".text\0\0\0"
            or unpack_from("<I", data, section+36)[0] != 0x60000020 or rva != 4096
            or not 0 < size <= length or offset + length != len(data)):
        raise ValueError("Expected one fixed AMD64 code section")
    image = _image([(b".text", data[offset:offset+size], size, 0x60000020)], 4096, 16384)
    check_program(image, cpu, "reference")
    (folder / "unit.exe").write_bytes(image)
    return image
