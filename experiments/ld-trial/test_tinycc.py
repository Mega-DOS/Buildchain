"""experiments/ld-trial/test_tinycc.py | Test the external compiler adapter.

Host checks for the bounded LD trial. See README.md for the Q35 companion.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
from pathlib import Path
import os
import re
import subprocess
from tempfile import TemporaryDirectory
import unittest

from build_tinycc import build, HERE
from ld_source import default_profile
from layout_case import SOURCE as LAYOUT_SOURCE
from link_object_case import SOURCE as LINK_OBJECT_SOURCE


class TinyCCTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = TemporaryDirectory()
        cls.addClassCleanup(work.cleanup)
        cls.compiler = Path(work.name) / "md-tcc"
        build(Path(os.environ["TINYCC"]), cls.compiler)

    def test_symbolic_call(self):
        lines = (HERE.parent / "ld/ld.c").read_bytes().splitlines(keepends=True)
        align, = (line for line in lines if line.startswith(b"static unsigned align("))
        source = align + b"long program_main(void) { return align(513, 512); }\n"
        asm = subprocess.check_output([self.compiler], input=source)
        self.assertTrue(asm.startswith(b".text\nalign:\n"))
        self.assertNotIn(b".globl align", asm)
        self.assertIn(b" call align\n", asm)
        self.assertIn(b" andq ", asm)
        self.assertIn(b" notq ", asm)
        self.assertIn(b" movl %eax, %eax", asm)

    def test_readers_and_spills(self):
        lines = (HERE.parent / "ld/ld.c").read_bytes().splitlines(keepends=True)
        readers = b"".join(line for line in lines if line.startswith(
            (b"static unsigned u16(", b"static unsigned u32(", b"static uint64_t u64(")))
        data = b"static const uint8_t obj[] = {16,50,84,118,152,186,220,254};\n"
        source = (b"typedef unsigned char uint8_t; typedef unsigned long uint64_t;\n" +
                  data + readers + b"long program_main(void) { return u64(0); }\n")
        asm = subprocess.check_output([self.compiler], input=source)
        self.assertEqual(asm.count(b".rdata\nobj:\n"), 1)
        self.assertEqual(asm.count(b" leaq obj(%rip)"), 2)
        self.assertEqual(asm.count(b" movl %eax, -12(%rbp)"), 2)
        self.assertIn(b" shlq $32,", asm)
        self.assertIn(b" .byte 254\n", asm)
        for bad in (source.replace(b"const ", b""), source.replace(b"static const", b"const"),
                    source.replace(data, data + data.replace(b"obj", b"other")),
                    source.replace(b"<< 8", b"<< i"), source.replace(b"u64(0)", b"u64(0) +")):
            with self.subTest(source=bad):
                p = subprocess.run([self.compiler], input=bad, capture_output=True)
                self.assertEqual(p.returncode, 1, p.stderr)
                self.assertEqual(p.stdout, b"")

    def test_symbolic_loop_and_data(self):
        ld = (HERE.parent / "ld/ld.c").read_bytes()
        source = (b"typedef unsigned char uint8_t;static const uint8_t obj[]={46,116,101,120,116,0,0,0};"
                  + default_profile(ld[ld.index(b"enum { LIMIT"):ld.index(b"static uint8_t obj")])
                  + ld[ld.index(b"enum kind"):ld.index(b"struct symbol")]
                  + ld[ld.index(b"static bool equal"):ld.index(b"static unsigned u16")]
                  + b"long program_main(void){if(by_index[ABI+1]){return 7;}"
                    b"return equal(obj,sections[CODE].name,8)+sections[DATA].attributes;}")
        asm = subprocess.check_output([self.compiler], input=source)
        for text in (b" call equal", b" subq $48, %rsp", b".bss\nby_index:\n .zero 56",
                     b".data\nsections:", b" jae ", b" je ", b" jmp ", b" movq %rdx, -24(%rbp)"):
            self.assertIn(text, asm)
        for line in asm.splitlines():
            if line.startswith(b" j"):
                self.assertEqual(asm.splitlines().count(line.split()[1] + b":"), 1)
        for target in re.findall(rb"leaq (\.Lstr\d+)\(%rip\)", asm):
            self.assertEqual(asm.splitlines().count(target + b":"), 1)
        for bad in (source + b" garbage", source.replace(b"i < n", b"i <="),
                    source.replace(b"++i", b"i = i % 3"), source + b"static int more = 1;"):
            p = subprocess.run([self.compiler], input=bad, capture_output=True)
            self.assertEqual(p.returncode, 1, p.stderr)
            self.assertEqual(p.stdout, b"")

    def test_parser_assembly(self):
        ld = (HERE.parent / "ld/ld.c").read_bytes()
        source = (b"typedef unsigned char uint8_t; typedef unsigned long uint64_t;"
                  b"static const uint8_t obj[]={0};"
                  + default_profile(ld[ld.index(b"enum { LIMIT"):ld.index(b"static uint8_t obj")])
                  + ld[ld.index(b"enum kind"):ld.index(b"struct symbol")]
                  + ld[ld.index(b"static bool equal"):ld.index(b"static void write_le")]
                  + ld[ld.index(b"static const char *read_sections"):ld.index(b"static const char *layout")]
                  + b"long program_main(void){return read_sections(1,0)!=nullptr;}")
        asm = subprocess.check_output([self.compiler], input=source)
        for op in (b" call read_sections", b" divl %ecx", b" imulq ", b" call equal", b".Lstr1:"):
            self.assertIn(op, asm)
        self.assertIn(b" movq $0, %rdx\n divl %ecx", asm)
        for line in asm.splitlines():
            if line.startswith(b" j"):
                self.assertEqual(asm.splitlines().count(line.split()[1] + b":"), 1)

    def test_layout_assembly(self):
        asm = subprocess.check_output([self.compiler], input=LAYOUT_SOURCE)
        for text in (b" call layout", b"image:", b"output:", b" movb ",
                     b"dos:", b"message:"):
            self.assertIn(text, asm)

    def test_link_object_assembly(self):
        asm = subprocess.check_output([self.compiler], input=LINK_OBJECT_SOURCE)
        for text in (b" call link_object", b" call resolve", b" call patch",
                     b"symbols:", b"culprit:", b"where:", b"value:"):
            self.assertIn(text, asm)
        self.assertIn(b"input:\n .byte 100\n .byte 134\n", asm)

    def test_no_word_load_from_byte_sized_bool(self):
        for index in (b"i", b"0"):
            source = (b"struct pair {bool a; bool b;};"
                      b"static struct pair t[]={{false,true},{true,true}};"
                      b"static long f(unsigned i){if(t[" + index + b"].a)return 5;return 6;}"
                      b"long program_main(void){return f(0);}")
            p = subprocess.run([self.compiler], input=source, capture_output=True)
            self.assertEqual(p.returncode, 1)
            self.assertIn(b"unsupported bool load", p.stderr)
            self.assertEqual(p.stdout, b"")

    def test_no_partial_output(self):
        for source in (b"long program_main(void) { return 1; } garbage",
                       b"int unused; long program_main(void) { return 1; }",
                       b"long program_main(void) { return 1; }\0",
                       b"long program_main(void) { return 1; }" + b" " * 131072,
                       b"long f(long x) {return x % x;} long program_main(void){return f(2);}",
                       b"long f(long x) {return x;}",
                       b"long f(long x) {if (x) return 1; return x / 3;} long program_main(void){return f(0);}"):
            with self.subTest(prefix=source[:32]):
                p = subprocess.run([self.compiler], input=source, capture_output=True)
                self.assertIn(p.returncode, (1, 2), p.stderr)
                self.assertEqual(p.stdout, b"")


if __name__ == "__main__":
    unittest.main()
