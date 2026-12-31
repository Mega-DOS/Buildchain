"""experiments/ld/test_ld.py | Compare whole images and rejection paths.

Use independent object records as well as AS. Core #73 and #74 run
the guest. See README.md for the ABI, transfer and image assumptions.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
from itertools import permutations
import json
import os
import re
from pathlib import Path
from struct import pack, unpack_from
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import build_ld as builder
from build_ld import seed
from tools.build.program import _image
from direct import CALLER, HELPER, THIRD, PROGRAM, RECORD, counted, expected as direct_image, failures
from direct import FOUR, FILL, four_image, four_failures, padded_caller

SPACE = 128 * 1024
ENTRY = b".text\n.globl program_main\nprogram_main:\n"
HAND = ENTRY + b" movq $42, %rax\n retq\n"
STUB = bytes.fromhex("e8 07000000 cd80 0f0b cccccc")
MOVE = bytes.fromhex("48 c7 c0 2a000000 c3")
TAG = b"MD0-SYSV-LP64-NR"


def example(code=MOVE, entry=0, addend=None, tag=TAG):
    """AMD64 COFF with one symbol and an optional call to that symbol at +1."""
    after_tag = 100 + len(code) + len(tag)
    reloc = b""
    if addend is not None:
        code = code[:1] + pack("<i", addend) + code[5:]
        reloc = pack("<IIH", 1, 0, 4)
    return (pack("<HHIIIHH", 0x8664, 2, 0, after_tag+len(reloc), 1, 0, 0)
            + pack("<8s8xIII4xH2xI", b".text", len(code), 100, after_tag if reloc else 0,
                   bool(reloc), 0x60300020)
            + pack("<8s8xII12xI", b".mdabi", len(tag), 100+len(code), 0x100800)
            + code + tag + reloc + pack("<IIIhHBB", 0, 4, entry, 1, 0, 2, 0)
            + pack("<I", 17) + b"program_main\0")


def change(obj, pos, data):
    return obj[:pos] + data + obj[pos+len(data):]


def expected(code=STUB + MOVE, *others, stack=16384):
    return _image([(b".text", code, len(code), 0x60000020), *others], 4096, stack)


def tool_object(bss=524288, stack=262144, tag=TAG):
    """Independent four-section object. Only .text and .bss belong in the PE."""
    return (pack("<HHIIIHH", 0x8664, 4, 0, 196+len(tag), 1, 0, 0)
            + pack("<8s8xII12xI", b".text", 8, 180, 0x60300020)
            + pack("<8s8xII12xI", b".bss", bss, 0, 0xc0400080)
            + pack("<8s8xII12xI", b".mdstack", 8, 188, 0x100800)
            + pack("<8s8xII12xI", b".mdabi", len(tag), 196, 0x100800)
            + MOVE + pack("<Q", stack) + tag
            + pack("<IIIhHBB", 0, 4, 0, 1, 0, 2, 0) + pack("<I", 17) + b"program_main\0")


class LinkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.tools = Path(tmp.name)
        assembler = builder.HERE.parent / "as"
        for name, sources in (("as", [assembler / "as.c", assembler / "host_streams.c"]),
                              ("ld", [builder.SOURCE, assembler / "host_streams.c"]),
                              ("limits", [builder.HERE / "test_limits.c"])):
            subprocess.run([seed.PORT.cpu.compiler()[0], "-std=c23", "-Wall", "-Wextra", "-Werror",
                            "-O2", "-iquote", seed.CORE / seed.ENTRY.parent,
                            *sources, "-o", cls.tools / name], check=True)

    def run_tool(self, data, tool="ld", status=0, capacity=SPACE+4096, log=512):
        p = subprocess.run([self.tools / tool, str(capacity), str(log)], input=data, capture_output=True)
        self.assertEqual(p.returncode, status, p.stderr)
        if status:
            return p.stdout, p.stderr
        self.assertEqual(p.stderr, b"linked\r\n" if tool == "ld" else b"assembled\r\n")
        return p.stdout

    def reject(self, obj, message):
        image, log = self.run_tool(obj, status=1)
        self.assertEqual(image, b"")
        self.assertTrue(log.endswith(b"\r\n"))
        self.assertIn(message, log)

    def test_documented_programs(self):
        # Assemble the published examples verbatim. Both should still
        # return 42, with the larger example reserving virtual storage.
        root = Path(__file__).resolve().parents[2]
        large = expected(STUB + MOVE, (b".bss", b"", 524288, 0xc0000080), stack=262144)
        for page, obj, image in (("experiments/as/README.md", example(), expected()),
                                 ("README.md", tool_object(), large)):
            with self.subTest(page=page):
                source, = re.findall(rb"^```asm\n(.*?)^```$", (root / page).read_bytes(), re.M | re.S)
                actual = self.run_tool(source, "as")
                self.assertEqual(actual, obj)
                self.assertEqual(self.run_tool(actual), image)

    def test_whole_image_and_real_assembler(self):
        self.assertEqual(self.run_tool(HAND, "as"), example())
        self.assertEqual(self.run_tool(example()), expected())
        # The entry can follow a local helper. Its displacement must move too.
        code = b"\xc3" + MOVE
        self.assertEqual(self.run_tool(example(code, 1)), expected(change(STUB, 1, b"\x08") + code))

    def test_direct_inputs(self):
        # Inspect the actual AS bytes before LD. In the caller row 1 is
        # undefined. In the helper the same name is exported in row 0.
        caller, helper, third = [self.run_tool(src, "as") for src in (CALLER, HELPER, THIRD)]
        for obj, raw in ((caller, 247), (helper, 244), (third, 111)):
            count, = unpack_from("<H", obj, 2)
            self.assertEqual(obj[20+40*(count-1):20+40*count],
                             pack("<8s8xII12xI", b".mdabi", 32, raw, 0x100800))
            self.assertEqual(obj[raw:raw+32], RECORD)
        self.assertEqual(unpack_from("<II", caller, 8), (309, 3))
        self.assertEqual(unpack_from("<II", helper, 8), (296, 3))
        self.assertEqual(unpack_from("<II", third, 8), (153, 2))
        self.assertEqual(caller[327:345], pack("<8sIhHBB", b"helper", 0, 0, 0, 2, 0))
        self.assertEqual(helper[296:314], pack("<8sIhHBB", b"helper", 0, 1, 0, 2, 0))
        local = pack("<8sIhHBB", b"cell", 0, 4, 0, 3, 0)
        self.assertEqual(caller[345:363], local)
        self.assertEqual(helper[332:350], local)
        call = pack("<IIH", 5, 1, 4)
        pointer = pack("<IIH", 0, 2, 1)
        self.assertEqual(caller[279:309], call + pack("<IIH", 0, 1, 1) + pointer)
        self.assertEqual(helper[276:296], pointer * 2)
        self.assertEqual(third[143:153], call)
        self.assertEqual(caller[225:229], bytes(4))
        self.assertEqual(unpack_from("<qq", caller, 231), (8, 0))
        self.assertEqual(unpack_from("<qq", helper, 228), (-1, 2))

    def test_direct_objects(self):
        caller, helper, third = [self.run_tool(src, "as") for src in (CALLER, HELPER, THIRD)]
        self.assertLess(len(third), len(caller))
        self.assertLess(len(caller), len(helper))
        for group in ((caller, helper), (caller, helper, third)):
            for order in permutations(group):
                self.assertEqual(self.run_tool(counted(*order)), direct_image(len(group) == 3))
        for label, bad, why in failures(caller, helper, third):
            with self.subTest(case=label):
                self.reject(bad, why)
        self.assertEqual(self.run_tool(counted(caller, helper)), direct_image())

    def test_four_ordinary_members(self):
        group = tuple(self.run_tool(source, "as") for source in FOUR)
        self.assertEqual(tuple(map(len, group)), (380, 197, 255, 162))
        self.assertEqual(len(counted(*group)), 1018)
        # Check the COFF sites before inspecting their final values. Each
        # call addresses symbol row 1, undefined in its own object.
        for member, target in zip(group, (b"helper", b"draw", b"glyph")):
            table, = unpack_from("<I", member, 8)
            reloc, = unpack_from("<I", member, 44)
            self.assertEqual(member[table+18:table+36], pack("<8sIhHBB", target, 0, 0, 0, 2, 0))
            self.assertEqual(unpack_from("<IIH", member, reloc), (5, 1, 4))
        self.assertEqual(unpack_from("<IIH", group[2], 205), (0, 1, 1))
        self.assertEqual(unpack_from("<q", group[2], 155), (1,))
        image = four_image()
        for order in permutations(group):
            with self.subTest(sizes=tuple(map(len, order))):
                actual = self.run_tool(counted(*order))
                self.assertEqual(actual, image)
                self.assertEqual(unpack_from("<I", actual, 232), (0x1000,))
                permissions = [unpack_from("<I", actual, 456+40*i+36)[0] for i in range(4)]
                self.assertEqual(permissions, [0x60000020, 0x40000040, 0xc0000040, 0xc0000080])
                # Follow entry -> caller -> helper -> draw -> glyph.
                for site, target in ((0, 52), (56, 20), (24, 36), (40, 12)):
                    opcode, delta = unpack_from("<Bi", actual, 1024+site)
                    self.assertEqual((opcode, site+5+delta), (0xe8, target))
                self.assertEqual(unpack_from("<Q", actual, 1536), (0x4000101c,))
                self.assertEqual(unpack_from("<QQ", actual, 2048), (0x4000100d, 0x40004000))
        for label, bad, why in four_failures(*group):
            with self.subTest(case=label):
                self.assertEqual(self.run_tool(bad, status=1), (b"", why + b"\r\n"))
        self.assertEqual(self.run_tool(counted(*group)), image)

    def test_four_member_capacity(self):
        rest = [self.run_tool(source, "as") for source in FOUR[1:]]
        full, over = [counted(self.run_tool(padded_caller(n), "as"), *rest) for n in (0, 1)]
        self.assertEqual((len(full), len(over)), (SPACE, SPACE+1))
        image = four_image(FILL)
        self.assertEqual(self.run_tool(full), image)
        self.assertEqual(self.run_tool(over, status=1), (b"", b"object limit\r\n"))
        self.assertEqual(self.run_tool(full, capacity=len(image)-1, status=1),
                         (image[:-1], b"output full\r\n"))
        self.assertEqual(self.run_tool(full, capacity=len(image)), image)

    def test_program_eligibility_and_legacy_boundary(self):
        # The output profile is fixed independently of all input declarations.
        obj = example(tag=RECORD)
        self.assertEqual(self.run_tool(PROGRAM + HAND, "as"), obj)
        self.assertEqual(self.run_tool(obj), self.run_tool(example()))
        self.assertEqual(self.run_tool(obj)[160:192], RECORD)
        leaf = self.run_tool(PROGRAM + b".text\nretq", "as")
        for i in range(3):
            for tag in (TAG, TAG + RECORD[16:], RECORD[:19], RECORD + b"\0"):
                group = [leaf, leaf]
                group.insert(i, example(tag=tag))
                self.reject(counted(*group), f"program ABI input {i+1}".encode())
        for offset in range(32):
            bad = change(obj, 108+offset, bytes([RECORD[offset] ^ 1]))
            reason = b"program role" if offset == 18 else b"program ABI"
            self.reject(bad, reason)
            self.reject(counted(leaf, bad), reason + b" input 2")
        for role in (2, 4, 8, 16, 32, 64, 128, 3, 9, 255):
            self.reject(counted(change(obj, 126, bytes([role])), leaf), b"program role input 1")
        # Ignore a decoy in the payload, even with an exact program record.
        decoy = example(RECORD + MOVE, entry=32, tag=change(RECORD, 18, b"\x08"))
        self.reject(counted(leaf, decoy), b"program role input 2")
        self.reject(counted(leaf, change(obj, 0, b"\xaa")), b"AMD64 COFF header input 2")
        self.reject(counted(change(obj, 92, b"\x01"), leaf), b"program ABI input 1")
        self.reject(counted(change(obj, 60, b".other"), leaf), b"unexpected section input 1")
        self.reject(counted(leaf, change(obj, 80, b"\x64")), b"section extent input 2")
        self.reject(counted(change(obj, 152, b"\x02"), leaf), b"symbol extent input 1")
        # Duplicate the removable record and update all displaced file offsets.
        two = obj[:100] + obj[60:100] + obj[100:140] + RECORD + obj[140:]
        for pos, value in ((2, 3), (8, 212), (40, 140), (80, 148), (120, 180)):
            two = change(two, pos, pack("<H", value))
        self.reject(counted(leaf, two), b"unexpected section input 2")
        self.assertEqual(self.run_tool(counted(leaf, obj)), self.run_tool(counted(obj, leaf)))

    def test_counted_input_framing_and_all_markers(self):
        obj = example(tag=RECORD)
        leaf = self.run_tool(PROGRAM + b".text\nretq", "as")
        group = counted(obj, leaf)
        for data, reason in (
                (b"MDL0", b"MDL0 header"), (counted(), b"MDL0 count"),
                (counted(obj), b"MDL0 count"), (counted(obj, leaf, leaf, leaf, leaf), b"MDL0 count"),
                (group[:10], b"member length input 1"), (counted(obj, b""), b"member extent input 2"),
                (change(group, 8, pack("<I", 0xffffffff)), b"member extent input 1"),
                (group + b"x", b"MDL0 trailing bytes"), (b"MDL1" + group[4:], b"AMD64 COFF header"),
                (counted(obj[:-1], leaf), b"string table input 1"),
                (counted(obj, leaf[:19]), b"AMD64 COFF header input 2"),
                (counted(obj, change(leaf, 8, pack("<I", len(leaf)+1))), b"object bounds input 2")):
            with self.subTest(reason=reason):
                self.reject(data, reason)
        for i in range(3):
            group = [obj, leaf, leaf]
            group[i] = group[i].replace(RECORD, b"?" + RECORD[1:])
            self.reject(counted(*group), f"program ABI input {i+1}".encode())

    def test_local_names_cannot_satisfy_imports_or_collide_across_objects(self):
        a = self.run_tool(CALLER, "as")
        b = self.run_tool(HELPER.replace(b".globl helper", b""), "as")
        self.reject(counted(a, b), b"unresolved symbol input 1 OBJECT .text+5 helper")
        # Both definitions are unused. Their collision must still be fatal.
        pair = [self.run_tool(PROGRAM + b".text\n.globl other\nother:\n" + body, "as")
                for body in (b"retq", b"movq $1, %rax\nretq")]
        for left, right in permutations(pair):
            out, log = self.run_tool(counted(left, example(tag=RECORD), right), status=1)
            self.assertFalse(out)
            self.assertRegex(log, rb"duplicate definition input (3 and input 1|1 and input 3) other")
        # The names match, but these are local symbols with equal-length
        # bodies. Only lexicographic comparison can distinguish the bytes.
        same = [self.run_tool(PROGRAM + b".text\ncell:\nmovq $" + byte + b", %rax\nretq\n.data\n.quad cell", "as")
                for byte in (b"2", b"1")]
        self.assertEqual(len(same[0]), len(same[1]))
        text = STUB + MOVE + b"".join(bytes.fromhex("48c7c0") + pack("<I", i) + b"\xc3"
                                      for i in (1, 2))
        image = expected(text, (b".data", pack("<QQ", 0x40001014, 0x4000101c), 16, 0xc0000040))
        for order in permutations([example(tag=RECORD), *same]):
            self.assertEqual(self.run_tool(counted(*order)), image)

    def test_cross_object_addends_and_endpoints(self):
        caller, helper = [self.run_tool(src, "as") for src in (CALLER, HELPER)]
        # The byte after the patch would be in the next contribution.
        self.reject(counted(change(caller, 289, pack("<I", 1)), helper),
                    b"relocation site input 1 OBJECT .rdata+1 helper")
        self.reject(counted(caller, change(helper, 280, pack("<I", 0xffffffff))),
                    b"symbol index input 2 OBJECT .rdata+0")
        for addend in (-7, 9, (1 << 31)-4):
            # The helper begins three bytes after the call.
            data = counted(change(caller, 225, pack("<i", addend)), helper)
            self.assertEqual(self.run_tool(data), change(direct_image(), 1041, pack("<i", addend+3)))
        self.reject(counted(change(caller, 225, pack("<i", (1 << 31)-3)), helper),
                    b"REL32 range input 1 OBJECT .text+5 helper [-2147483648,2147483647] value=2147483648")
        # A smaller provider precedes the caller. Its call target is 17
        # bytes behind the end of the displacement.
        small = self.run_tool(PROGRAM + b".text\n.globl helper\nhelper:\nmovq $42, %rax\nretq", "as")
        data = counted(change(caller, 225, pack("<i", -(1 << 31)+17)), small)
        self.assertEqual(self.run_tool(data)[1049:1053], pack("<i", -(1 << 31)))
        self.reject(counted(change(caller, 225, pack("<i", -(1 << 31)+16)), small),
                    b"value=-2147483649")
        for addend in (-0x40001018, -1, (1 << 63)-1):
            data = counted(change(caller, 231, pack("<q", addend)), helper)
            self.assertEqual(self.run_tool(data), change(direct_image(), 1536, pack("<Q", 0x40001018+addend)))
        self.reject(counted(change(caller, 231, pack("<q", -0x40001019)), helper),
                    b"ADDR64 range input 1 OBJECT .rdata+0 helper [0,18446744073709551615] value=-1")

    def test_aggregate_limits_and_retry(self):
        leaf = self.run_tool(PROGRAM + b".text\nretq", "as")
        full = counted(example(b"\xc3" * (SPACE - 167 - len(leaf) - 16), tag=RECORD), leaf)
        self.assertEqual(len(full), SPACE)
        product = self.run_tool(full)
        self.assertEqual(len(product), 131584)
        self.reject(full + b"x", b"object limit")
        self.assertEqual(self.run_tool(full, capacity=len(product)-1, status=1),
                         (product[:-1], b"output full\r\n"))
        self.assertEqual(self.run_tool(full, capacity=len(product)), product)
        for delta in (0, 1):
            names = b"".join(f".globl s{i}\ns{i}:\n".encode() for i in range(1023+delta))
            symbols = self.run_tool(PROGRAM + b".text\n" + names + b"retq", "as")
            calls = self.run_tool(PROGRAM + b".extern program_main\n.text\n" + b"call program_main\n" * (4095+delta), "as")
            bss = self.run_tool(PROGRAM + f".text\nretq\n.bss\n.zero {768*1024-8+delta}".encode(), "as")
            for group, why in (
                    ((example(tag=RECORD), symbols), b"object bounds input 2"),
                    ((example(b"\xe8\0\0\0\0\xc3", addend=0, tag=RECORD), calls), b"relocation limit input 2"),
                    ((tool_object(tag=RECORD, bss=8), bss), b"section limit input 1")):
                if delta:
                    self.reject(counted(*group), why)
                else:
                    self.run_tool(counted(*group))

    def test_combined_stack_requests(self):
        for size in (4096, 16384, 262144):
            obj = self.run_tool(PROGRAM + f".stack {size}\n.text\nretq".encode(), "as")
            image = self.run_tool(counted(example(tag=RECORD), obj))
            self.assertEqual(unpack_from("<QQ", image, 288), (size, size))
            self.run_tool(counted(obj, tool_object(tag=RECORD, stack=size)))
        self.reject(counted(obj, tool_object(tag=RECORD, stack=4096)), b"conflicting stack input 2")

    def test_rel32(self):
        # Call from byte 1 to byte 0. S + A - (P+4) = A - 5.
        code = bytes.fromhex("e8 00000000 c3 c3")
        for add in (0, -8, 9, -(1 << 31)+5):
            self.assertEqual(self.run_tool(example(code, 0, add)),
                             expected(STUB + change(code, 1, pack("<i", add-5))))
        # Target at +6 gives A + 1, including the largest legal displacement.
        upper = (1 << 31)-1
        self.assertEqual(self.run_tool(example(code, 6, upper-1)),
                         expected(change(STUB, 1, b"\x0d") + change(code, 1, pack("<i", upper))))
        for entry, add, result in ((0, -(1 << 31)+4, -2147483649), (6, upper, 2147483648)):
            self.reject(example(code, entry, add),
                        b"REL32 range OBJECT .text+1 program_main [-2147483648,2147483647] value="
                        + str(result).encode())

    def test_addresses_and_bss(self):
        subprocess.run([self.tools / "limits"], check=True)
        source = HAND + b".rdata\n.quad cell+8\n.data\n.quad cell-4\n.bss\ncell:\n.zero 16\n"
        for add in (-4, -0x40004000, (1 << 63)-1):
            obj = self.run_tool(source, "as")
            offset, = unpack_from("<I", obj, 120)
            obj = change(obj, offset, pack("<q", add))
            self.assertEqual(self.run_tool(obj), expected(
                STUB + MOVE, (b".rdata", pack("<Q", 0x40004008), 8, 0x40000040),
                (b".data", pack("<Q", 0x40004000+add), 8, 0xc0000040),
                (b".bss", b"", 16, 0xc0000080)))
        self.reject(change(obj, offset, pack("<q", -0x40004001)),
                    b"ADDR64 range OBJECT .data+0 cell [0,18446744073709551615] value=-1")
        self.reject(change(obj, 160, b"\x01"), b"BSS payload")

    def test_virtual_limits_and_stack_fields(self):
        # Include the three measured seed .bss sizes and a page boundary.
        for size in (131072, 131073, 131704, 284736, 269432, 524288, 786432):
            src = HAND + f".bss\n.zero {size}\n.stack 262144".encode()
            obj = tool_object(size)
            self.assertEqual(self.run_tool(src, "as"), obj)
            image = self.run_tool(obj)
            self.assertEqual(image, expected(STUB + MOVE, (b".bss", b"", size, 0xc0000080),
                                             stack=262144))
            self.assertEqual(len(image), 1536)
            self.assertEqual(unpack_from("<QQ", image, 216+72), (262144, 262144))
            self.assertEqual(unpack_from("<I", image, 216+56), (8192 + (size+4095)//4096*4096,))
        # Explicit default and an omitted request produce identical images.
        for stack in (4096, 16384, 262144):
            obj = self.run_tool(f".stack {stack}\n".encode() + HAND, "as")
            self.assertEqual(self.run_tool(obj), expected(stack=stack))
        for bad in (786433, 0xffffffff):
            self.reject(tool_object(bss=bad), b"section fields")
        image = expected(STUB + MOVE, (b".bss", b"", 524288, 0xc0000080), stack=262144)
        self.assertEqual(self.run_tool(tool_object(), status=1, capacity=len(image)-1),
                         (image[:-1], b"output full\r\n"))
        self.assertEqual(self.run_tool(tool_object(), capacity=len(image)), image)

    def test_stack_and_last_bss_symbol(self):
        # All six COFF sections, a relocation to the last accepted byte
        # and a rounded .bss with no corresponding raw bytes in the file.
        source = (HAND + b".rdata\n.quad end\n.data\n.quad end-7\n.bss\n"
                  b".zero 524287\nend:\n.stack 262144\n.zero 1")
        obj = self.run_tool(source, "as")
        self.assertEqual(unpack_from("<H", obj, 2), (6,))
        self.assertEqual(self.run_tool(obj), expected(
            STUB + MOVE, (b".rdata", pack("<Q", 0x40083fff), 8, 0x40000040),
            (b".data", pack("<Q", 0x40083ff8), 8, 0xc0000040),
            (b".bss", b"", 524288, 0xc0000080), stack=262144))
        # The pointer may not turn the stack record into an address.
        table, = unpack_from("<I", obj, 8)
        self.reject(change(obj, table+18+8, pack("<IH", 0, 5)), b"symbol extent")

    def test_stack_rejections(self):
        for value in (0, 4095, 4097, 262145, 266240, (1 << 32)+4096, (1 << 64)-1):
            self.reject(tool_object(stack=value), b"stack size")
        obj = tool_object()
        for pos, value, reason in (
                (100, b".other\0\0", b"unexpected section"),
                (108, b"\x01", b"section fields"),
                (116, bytes(4), b"section fields"),
                (120, b"\xbb", b"section extent"),
                (124, b"\xd4", b"section fields"),
                (132, b"\x01", b"stack size"),
                (136, bytes(4), b"section fields"),
                (196, b"!", b"ABI marker"),
                (212+12, b"\x03", b"symbol extent"),
                (212+12, b"\x04", b"symbol extent")):
            with self.subTest(pos=pos):
                self.reject(change(obj, pos, value), reason)
        # Preserve raw contiguity so the short record itself must fail.
        short = change(change(obj, 116, b"\x07"), 160, b"\xc3")
        self.reject(change(short[:195] + short[196:], 8, pack("<I", 211)), b"stack size")
        # Duplicate request and an otherwise valid request before .bss.
        self.reject(change(obj, 60, obj[100:140]), b"unexpected section")
        misplaced = obj[:60] + obj[100:140] + obj[60:100] + obj[140:]
        self.reject(misplaced, b"unexpected section")

    def test_demands_and_entry(self):
        ext = b".extern callee\n"
        self.assertEqual(self.run_tool(self.run_tool(ext + HAND, "as")), expected())
        self.reject(self.run_tool(ext + ENTRY + b"call callee\nretq", "as"),
                    b"unresolved symbol OBJECT .text+1 callee")
        self.reject(self.run_tool(ext + HAND + b".data\n.quad callee", "as"),
                    b"unresolved symbol OBJECT .data+0 callee")
        self.reject(self.run_tool(HAND.replace(b"program_main", b"other"), "as"), b"missing program_main")
        self.reject(self.run_tool(b".text\nretq\n.data\n.globl program_main\nprogram_main:\n.zero 8", "as"),
                    b"wrong entry")
        self.reject(change(example(), 140, b"\x03"), b"wrong entry")
        obj = self.run_tool(HAND + b".globl x\nx:\nretq\n.globl y\ny:\nretq", "as")
        table, = unpack_from("<I", obj, 8)
        self.reject(change(obj, table+36, b"x"), b"duplicate name x")

    def test_headers_and_sections(self):
        for obj in (b"", b"short", change(example(), 0, b"\x00"), change(example(), 16, b"\x01")):
            self.reject(obj, b"AMD64 COFF header")
        for pos, value, reason in (
                (2, b"\x01", b"object bounds"), (8, b"\xff", b"object bounds"),
                (12, b"\xff", b"object bounds"), (20, b".data", b"unexpected section"),
                (36, b"\x00", b"section fields"), (40, b"\x63", b"section extent"),
                (44, b"\x01", b"section fields"), (56, b"\xff", b"section fields"),
                (60, b".text\0", b"unexpected section"), (108, b"!", b"ABI marker"),
                (132, b"\x08", b"symbol extent"), (136, b"\x02", b"symbol extent"),
                (141, b"\x01", b"symbol class"), (128, b"\x05", b"symbol name offset"),
                (146, b"1", b"invalid symbol name"), (149, b"\r", b"invalid symbol name"),
                (158, b"!", b"long symbol")):
            with self.subTest(pos=pos):
                self.reject(change(example(), pos, value), reason)
        self.reject(example()[:-1], b"string table")
        self.reject(example() + b"x", b"string table")

    def test_one_removable_marker(self):
        obj = example()
        self.reject(change(obj, 60, b".data\0"), b"unexpected section")
        self.reject(change(obj, 96, bytes(4)), b"section fields")
        self.reject(change(obj, 76, b"\x0f"), b"ABI marker")
        # Insert a second marker header and adjust the raw offsets.
        two = obj[:100] + obj[60:100] + obj[100:124] + TAG + obj[124:]
        for pos, value in ((2, 3), (8, 180), (40, 140), (80, 148), (120, 164)):
            two = change(two, pos, pack("<H", value))
        self.reject(two, b"unexpected section")

    def test_unused_declarations_and_symbol_bounds(self):
        obj = self.run_tool(b".extern skip\n" + HAND, "as")
        table, = unpack_from("<I", obj, 8)
        self.reject(change(obj, table+5, b"x"), b"symbol padding")
        self.reject(change(obj, table+8, b"\x01"), b"external symbol")
        self.reject(change(obj, table+16, b"\x03"), b"external symbol")
        self.reject(change(obj, table+18+8, b"\x09"), b"symbol extent")
        self.reject(change(obj, table+18+14, b"\x01"), b"symbol class")

    def test_relocation_tables(self):
        code = bytes.fromhex("e8 00000000 c3")
        obj = example(code, 0, 0)
        at = 100+len(code)+16
        for pos, value, reason in ((44, b"\x00", b"relocation extent"), (52, b"\x02", b"relocation extent"),
                                   (at, b"\x03", b"relocation site"), (at+4, b"\x01", b"symbol index"),
                                   (at+8, b"\x01", b"relocation kind")):
            self.reject(change(obj, pos, value), reason)
        obj = self.run_tool(ENTRY + b"call program_main\ncall program_main\nretq", "as")
        at, = unpack_from("<I", obj, 44)
        self.reject(change(obj, at+10, pack("<I", 3)), b"relocation site")

    def test_workspace(self):
        # 151 bytes of headers, tag, symbol and strings in a minimal object.
        obj = example(b"\xc3" * (SPACE-151))
        self.assertEqual(len(obj), SPACE)
        self.assertEqual(self.run_tool(obj), expected(STUB + b"\xc3" * (SPACE-151)))
        self.reject(obj+b"x", b"object limit")
        self.run_tool(self.run_tool(ENTRY + b"call program_main\n" * 4096, "as"))
        names = b"".join(f".globl s{i}\ns{i}:\n".encode() for i in range(255))
        self.run_tool(self.run_tool(ENTRY + names + b"retq", "as"))

    def test_short_output_and_retry(self):
        image = expected()
        for length in (0, 1, len(image)-1):
            self.assertEqual(self.run_tool(example(), status=1, capacity=length),
                             (image[:length], b"output full\r\n"))
        self.assertEqual(self.run_tool(example(), status=2, log=5), (image, b"linke"))
        self.assertEqual(self.run_tool(example(), capacity=len(image)), image)

class BuildTests(unittest.TestCase):
    def test_failed_manifest_preserves_published_pair(self):
        with TemporaryDirectory() as folder:
            output = Path(folder)
            files = [output / name for name in ("LD.EXE", "manifest.json")]
            builder.publish(output)
            before = [path.read_bytes() for path in files]
            replace = Path.replace

            def fail_manifest(path, target):
                if target == files[1]:
                    raise OSError("manifest replacement failed")
                return replace(path, target)

            with patch.object(Path, "replace", fail_manifest), patch.object(
                    builder, "build", return_value=(b"different", {"sha256": "unused"})):
                with self.assertRaisesRegex(OSError, "manifest replacement failed"):
                    builder.publish(output)
            self.assertEqual([path.read_bytes() for path in files], before)

    def test_repeat_and_failed_link(self):
        with TemporaryDirectory() as folder:
            output = Path(folder)
            files = [output / name for name in ("LD.EXE", "manifest.json")]
            builder.publish(output)
            image, record = before = [path.read_bytes() for path in files]
            builder.publish(output)
            self.assertEqual([path.read_bytes() for path in files], before)
            manifest = json.loads(record)
            self.assertEqual(manifest["bytes"], len(image))
            self.assertEqual(manifest["sha256"], sha256(image).hexdigest())
            self.assertEqual(manifest["source_sha256"], sha256(builder.SOURCE.read_bytes()).hexdigest())
            self.assertEqual(manifest["file"], "LD.EXE")
            self.assertEqual(manifest["core"], seed.CORE_REV)
            self.assertEqual(manifest["experiment"], "ld")
            seed.check_program(image, seed.PORT.cpu, builder.SOURCE)
            missing = str(output / "missing-linker")
            with patch.dict(os.environ, LLD_LINK=missing), self.assertRaises(FileNotFoundError) as error:
                builder.publish(output)
            self.assertEqual(error.exception.filename, missing)
            self.assertEqual([path.read_bytes() for path in files], before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
