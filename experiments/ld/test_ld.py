"""experiments/ld/test_ld.py | Compare whole images and rejection paths.

Use independent object records as well as AS. Core #73 and #74 run
the guest. See README.md for the ABI, transfer and image assumptions.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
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

SPACE = 128 * 1024
ENTRY = b".text\n.globl program_main\nprogram_main:\n"
HAND = ENTRY + b" movq $42, %rax\n retq\n"
STUB = bytes.fromhex("e8 07000000 cd80 0f0b cccccc")
MOVE = bytes.fromhex("48 c7 c0 2a000000 c3")
TAG = b"MD0-SYSV-LP64-NR"


def example(code=MOVE, entry=0, addend=None):
    """AMD64 COFF with one symbol and an optional call to that symbol at +1."""
    after_tag = 100 + len(code) + 16
    reloc = b""
    if addend is not None:
        code = code[:1] + pack("<i", addend) + code[5:]
        reloc = pack("<IIH", 1, 0, 4)
    return (pack("<HHIIIHH", 0x8664, 2, 0, after_tag+len(reloc), 1, 0, 0)
            + pack("<8s8xIII4xH2xI", b".text", len(code), 100, after_tag if reloc else 0,
                   bool(reloc), 0x60300020)
            + pack("<8s8xII12xI", b".mdabi", 16, 100+len(code), 0x100800)
            + code + TAG + reloc + pack("<IIIhHBB", 0, 4, entry, 1, 0, 2, 0)
            + pack("<I", 17) + b"program_main\0")


def change(obj, pos, data):
    return obj[:pos] + data + obj[pos+len(data):]


def expected(code=STUB + MOVE, *others, stack=16384):
    return _image([(b".text", code, len(code), 0x60000020), *others], 4096, stack)


def tool_object(bss=524288, stack=262144):
    """Independent four-section object. Only .text and .bss belong in the PE."""
    return (pack("<HHIIIHH", 0x8664, 4, 0, 212, 1, 0, 0)
            + pack("<8s8xII12xI", b".text", 8, 180, 0x60300020)
            + pack("<8s8xII12xI", b".bss", bss, 0, 0xc0400080)
            + pack("<8s8xII12xI", b".mdstack", 8, 188, 0x100800)
            + pack("<8s8xII12xI", b".mdabi", 16, 196, 0x100800)
            + MOVE + pack("<Q", stack) + TAG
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
