"""experiments/ccstream/test_cc.py | Check the native COPY compiler on the host.

See README.md for the distinction between the text model and Core #75.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
import json
from pathlib import Path
from struct import pack_into
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import build_cc as builder
from build_cc import seed
from model import GRANTS, INPUT, LOG, OUTPUT, launch, run

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ld-trial"))
from ld_source import default_profile
from layout_case import SOURCE as LAYOUT_SOURCE
from link_object_case import OBJECT as LINK_OBJECT, SOURCE as LINK_OBJECT_SOURCE

COPY = (builder.HERE / "copy.c").read_bytes()
LINEAR = (builder.HERE.parent / "cc65/linear.c").read_bytes()


class CompilerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.work = Path(folder.name)
        here = builder.HERE.parent
        for src in (builder.SOURCE, here / "as/as.c", here / "ld/ld.c"):
            subprocess.run([seed.PORT.cpu.compiler()[0], "-std=c23", "-Wall", "-Wextra", "-Werror",
                            "-O2", "-iquote", seed.CORE / seed.ENTRY.parent, src,
                            here / "as/host_streams.c", "-o", cls.work / src.stem], check=True)

    def invoke(self, tool, data, status=0, capacity=32768, log=512):
        proc = subprocess.run([self.work / tool, str(capacity), str(log)],
                              input=data, capture_output=True, timeout=10)
        self.assertEqual(proc.returncode, status, proc.stderr)
        if not status:
            if tool == "cc":
                self.assertEqual(proc.stderr,
                                 f"arena={len(data)+len(proc.stdout)} stack_sample=0\r\n".encode())
            else:
                self.assertEqual(proc.stderr, {"as": b"assembled\r\n", "ld": b"linked\r\n"}[tool])
        return proc.stdout, proc.stderr

    def translate(self, source=COPY, capacity=32768, artifact_capacity=16384):
        assembly, _ = self.invoke("cc", source, capacity=capacity)
        obj, _ = self.invoke("as", assembly, capacity=artifact_capacity)
        image, _ = self.invoke("ld", obj, capacity=artifact_capacity)
        self.assertIn(b"MD0-SYSV-LP64-NR", obj)
        seed.check_program(image, seed.PORT.cpu, builder.SOURCE)
        return assembly, obj, image

    def test_actual_tools_and_edited_source(self):
        normal = self.translate()
        inverted = self.translate(COPY.replace(b"return byte;", b"return 255 - byte;"))
        for a, b in zip(normal, inverted):
            self.assertNotEqual(a, b)
        self.assertEqual(self.translate(COPY.replace(b"\n", b"\r\n")), normal)
        self.assertEqual(normal[0].count(b" int $129\n"), 2)
        self.assertEqual(normal[2].count(b"\xcd\x81"), 2)
        payload = bytes(range(256)) + b"//\0\x1d\r\n\xff"
        self.assertEqual(run(normal[0], payload), (0, payload, b""))
        self.assertEqual(run(inverted[0], payload), (0, bytes(255-x for x in payload), b""))
        self.assertEqual(run(normal[0]), (0, b"", b""))

    def test_previous_program_and_independent_stream_client(self):
        assembly, obj, image = self.translate(LINEAR)
        self.assertNotIn(b"int $129", assembly)
        self.assertEqual(run(assembly), (29, b"", b""))
        self.assertEqual((len(obj), len(image)), (351, 1024))
        self.assertIn(b" subq $16, %rsp", assembly)
        self.assertIn(b" subq $32, %rsp", assembly)
        source = b"""long write_byte(long x);
                     long stream_main(void) {
                         long n = 0; /* no input required */
                         while (n < 8) {
                             if (write_byte(65 + n)) { return 4; }
                             n = n + 1;
                         }
                         return 0;
                     }"""
        assembly, _, _ = self.translate(source)
        self.assertEqual(run(assembly, record=launch(GRANTS[2:])), (0, b"ABCDEFGH", b""))
        self.assertEqual(run(assembly, capacity=1), (4, b"A", b""))

        diagnostic = b"""long have_log(void);
                            long write_log_byte(long byte);
                            long stream_main(void) {
                                if (have_log()) return write_log_byte(90);
                                return 5;
                            }"""
        assembly, _, _ = self.translate(diagnostic)
        self.assertIn(b"write_log_byte:", assembly)
        self.assertEqual(run(assembly), (0, b"", b"Z"))
        self.assertEqual(run(assembly, record=launch(GRANTS[1:])), (5, b"", b""))

    def test_linker_arithmetic(self):
        lines = (builder.HERE.parent / "ld/ld.c").read_bytes().splitlines(keepends=True)
        align, = (line for line in lines if line.startswith(b"static unsigned align("))
        asm, _, _ = self.translate(align + b"long program_main(void) { return align(-1, 512); }")
        self.assertNotIn(b".globl align", asm)
        self.assertIn(b" call align", asm)
        self.assertIn(b" andq ", asm)
        self.assertIn(b" notq ", asm)
        self.assertIn(b" movl %eax, %eax", asm)
        for bad in [b"align(1)", b"align(1, 2, 3)", b"align(1, 2) % 3", b"align(1, 2) &&"]:
            source = align + b"long program_main(void) {return " + bad + b";}"
            self.assertEqual(self.invoke("cc", source, 1)[0], b"")
        for bad in [b"static long program_main(void)", b"unsigned program_main(void)",
                    b"long f(long x, long y, long z, long w)"]:
            self.assertEqual(self.invoke("cc", bad + b"{return 1;}", 1)[0], b"")

    def test_little_endian_reads(self):
        lines = (builder.HERE.parent / "ld/ld.c").read_bytes().splitlines(keepends=True)
        readers = b"".join(line for line in lines if line.startswith(
            (b"static unsigned u16(", b"static unsigned u32(", b"static uint64_t u64(")))
        types = b"typedef unsigned char uint8_t; typedef unsigned long uint64_t;\n"
        data = b"static const uint8_t obj[] = {16,50,84,118,152,186,220,254};\n"
        main = b"long program_main(void) { return u64(0); }\n"
        source = types + data + readers + main
        asm, obj, exe = self.translate(source)
        self.assertIn(b" leaq obj(%rip)", asm)
        self.assertIn(b" shlq $32,", asm)
        self.assertIn(bytes.fromhex("1032547698badcfe"), obj)
        self.assertNotEqual(exe, self.translate(source.replace(b"254", b"126"))[2])
        for bad in (data + readers + main, types + data + data + readers + main,
                    source.replace(b"254", b"256"), source.replace(b"{16,", b"{,"),
                    source.replace(b"char", b"char long"), source.replace(b"obj[i]", b"other[i]"),
                    source.replace(b" << 16", b" << 32"), source.replace(b"<< 32", b"<< 64"),
                    source.replace(b"<< 8", b"<< i"), source.replace(b"<< 8", b"<< 8+1"),
                    source.replace(b"|", b"|||")):
            with self.subTest(source=bad):
                self.assertEqual(self.invoke("cc", bad, 1)[0], b"")

    def test_reusable_frame_slots(self):
        simple = b"long program_main(void) {return 3 + 2 * 4 - 1;}"
        assembly, _, _ = self.translate(simple)
        self.assertEqual(run(assembly)[0], 10)
        self.assertNotIn(b"subq", self.translate(b"long program_main(void){return 3;}")[0])
        # First two arguments must survive calls while computing the third.
        nested = (b"long id(long n){return n;} long sum(long x,long y,long z){return x-y+z;}"
                  b"long program_main(void){return sum(id(20),id(6),sum(id(8),id(2),id(4)));}")
        asm, _, _ = self.translate(nested)
        self.assertEqual(run(asm)[0], 24)
        self.assertIn(b" subq $32, %rsp", asm)
        locals32 = b"".join(f"long v{i} = {i};".encode() for i in range(32))
        asm, _, _ = self.translate(b"long program_main(void){" + locals32 + b"return v0+v31;}")
        self.assertIn(b" subq $272, %rsp", asm)
        self.assertEqual(run(asm)[0], 31)

    def test_boolean_parameters_and_locals(self):
        source = (b"bool choose(bool yes, unsigned value){bool ready=yes;"
                  b"if(ready)return value!=0;return false;}"
                  b"long program_main(void){bool answer=choose(true,7);return answer;}")
        asm, _, _ = self.translate(source)
        self.assertEqual(run(asm)[0], 1)
        for bad in (source.replace(b"bool ready=yes", b"bool ready"),
                    source.replace(b"bool yes", b"bool yes, bool no, bool a, bool b")):
            self.assertEqual(self.invoke("cc", bad, 1)[0], b"")

    def test_signed_word_cast_sign_extends(self):
        source = (b"typedef int int32_t;"
                  b"long program_main(void){unsigned bits=4294967288u;"
                  b"return (int32_t)bits<0?29:1;}")
        asm, _, _ = self.translate(source)
        self.assertIn(b" movq $-8, %rax", asm)
        self.assertIn(b" movslq %eax, %rax", asm)
        self.assertEqual(run(asm)[0], 29)

    def test_byte_promotions_and_wide_logical_operators(self):
        cases = (
            (b"typedef unsigned char uint8_t;long program_main(void){"
             b"uint8_t a=1;uint8_t b=2;return a-b;}", -1),
            (b"typedef unsigned char uint8_t;long program_main(void){"
             b"uint8_t a=255;uint8_t b=1;return a+b;}", 256),
            (b"typedef unsigned char uint8_t;long program_main(void){"
             b"uint8_t a=255;return a+1;}", 256),
            (b"typedef unsigned char uint8_t;long program_main(void){"
             b"uint8_t a=255;return a<<1;}", 510),
            (b"typedef unsigned char uint8_t;long program_main(void){"
             b"uint8_t a=0;return ~a;}", -1),
            (b"typedef unsigned long uint64_t;long program_main(void){"
             b"uint64_t flags=(uint64_t)1<<63;return flags&&1;}", 1),
            (b"typedef unsigned long uint64_t;long program_main(void){"
             b"uint64_t flags=(uint64_t)1<<63;return flags||0;}", 1),
        )
        compiler = seed.PORT.cpu.compiler()[0]
        for index, (source, expected) in enumerate(cases):
            with self.subTest(expected=expected, source=source):
                reference = self.work / f"integer-reference-{index}"
                check = f"int main(void){{return program_main()=={expected}?0:1;}}".encode()
                subprocess.run([compiler, "-std=c23", "-Wall", "-Wextra", "-Werror",
                                "-O2", "-x", "c", "-", "-o", reference],
                               input=source + check, check=True)
                subprocess.run([reference], check=True)
                assembly, _, _ = self.translate(source)
                self.assertEqual(run(assembly)[0], expected)

    def test_explicit_void_return(self):
        source = (b"static void stop(bool early){if(early)return;}"
                  b"long program_main(void){stop(true);return 7;}")
        asm, _, _ = self.translate(source)
        self.assertEqual(run(asm), (7, b"", b""))

    def test_else_if_chain(self):
        source = (b"long choose(long n){long result=11;if(n==1)result=7;"
                  b"else if(n==2)result=9;return result;}"
                  b"long program_main(void){return choose(2);}")
        asm, _, _ = self.translate(source)
        self.assertEqual(run(asm)[0], 9)

    def test_equal_and_section_layout(self):
        ld = (builder.HERE.parent / "ld/ld.c").read_bytes()
        source = (b"typedef unsigned char uint8_t;static const uint8_t obj[]={46,116,101,120,116,0,0,0};"
                  + default_profile(ld[ld.index(b"enum { LIMIT"):ld.index(b"static uint8_t obj")])
                  + ld[ld.index(b"enum kind"):ld.index(b"struct symbol")]
                  + ld[ld.index(b"static bool equal"):ld.index(b"static unsigned u16")]
                  + b"long program_main(void){if(by_index[ABI+1]){return 7;}"
                    b"return equal(obj,sections[CODE].name,8)+sections[DATA].attributes;}")
        asm, obj, _ = self.translate(source)
        self.assertIn(b" call equal", asm)
        self.assertIn(b" subq $48, %rsp", asm)
        self.assertIn(b".bss\nby_index:\n .zero 56", asm)
        self.assertIn(b".text" + bytes(7) + bytes.fromhex("20003060") + bytes(24) + b".rdata", obj)
        for before, after in [(b"[ABI+1]", b"[ABI+2]"), (b"[CODE]", b"[6]"),
                              (b"++i", b"++n"), (b"p[i]", b"b[i]"), (b"name[9]", b"name[8]"),
                              (b"CODE,", b"ABI,"), (b"raw,", b"size,"), (b".name =", b".raw ="),
                              (b"0x60300020", b"0x100000000"), (b"128*1024", b"65536*65536"),
                              (b"obj,sections", b"1,sections"), (b"!= p", b"!= missing")]:
            with self.subTest(before=before, after=after):
                self.assertEqual(self.invoke("cc", source.replace(before, after), 1)[0], b"")

    def test_continue_can_target_the_first_label(self):
        source = (b"long program_main(void){unsigned i=0;"
                  b"while(i<3){++i; if(i==2) continue;} return i;}")
        asm, _, _ = self.translate(source)
        self.assertEqual(asm.count(b" jmp .L0\n"), 2)
        bad = b"long program_main(void){if(1) continue; return 0;}"
        self.assertIn(b"continue outside loop", self.invoke("cc", bad, 1)[1])

    def test_section_parser(self):
        ld = (builder.HERE.parent / "ld/ld.c").read_bytes()
        source = (b"typedef unsigned char uint8_t; typedef unsigned long uint64_t;"
                  b"static const uint8_t obj[]={0};"
                  + default_profile(ld[ld.index(b"enum { LIMIT"):ld.index(b"static uint8_t obj")])
                  + ld[ld.index(b"enum kind"):ld.index(b"struct symbol")]
                  + ld[ld.index(b"static bool equal"):ld.index(b"static void write_le")]
                  + ld[ld.index(b"static const char *read_sections"):ld.index(b"static const char *layout")]
                  + b"long program_main(void){return read_sections(1,0)!=nullptr;}")
        asm, obj, _ = self.translate(source)
        for op in (b" call read_sections", b" movl %eax, (%rcx)", b" movq %rax, (%rcx)",
                   b" divl %ecx", b" call equal", b" imulq "):
            self.assertIn(op, asm)
        self.assertIn(b"truncated sections\0", obj)
        for before, after in [(b"->count =", b"->name ="), (b"->raw =", b"->bogus ="),
                              (b"&sections[next]", b"nullptr + 1"), (b"next == ZERO ?", b"next == ZERO ? nullptr +"),
                              (b"return read_sections(1,0)!=nullptr;", b"return i;"),
                              (b"++next;", b"++missing;"), (b"nullptr :", b"4 :"),
                              (b"by_index[i] =", b"by_index[i] = 4 +")]:
            with self.subTest(after=after):
                self.assertEqual(self.invoke("cc", source.replace(before, after), 1)[0], b"")

    def test_layout(self):
        asm, obj, image = self.translate(LAYOUT_SOURCE)
        for text in (b" call layout", b"image:", b"output:", b" movb ",
                     b"\ndos:", b"\nmessage:"):
            self.assertIn(text, asm)
        self.assertIn(bytes((17, 34, 51, 68)), obj)
        self.assertEqual(len(image) % 512, 0)

    def test_link_object(self):
        reference = self.work / "link-object-reference"
        main = (b"\n_Static_assert(sizeof(unsigned)==4 && sizeof(long)==8 && sizeof(void *)==8, "
                b"\"LP64 required\");\n"
                b"_Static_assert(__BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__, \"little endian required\");\n"
                b"int main(void) { return program_main() == 0 ? 0 : 1; }\n")
        subprocess.run([seed.PORT.cpu.compiler()[0], "-std=c23", "-O2", "-x", "c", "-",
                        "-o", reference], input=LINK_OBJECT_SOURCE + main, check=True)
        subprocess.run([reference], check=True)
        asm, obj, image = self.translate(LINK_OBJECT_SOURCE, capacity=131072,
                                         artifact_capacity=32768)
        for text in (b" call link_object", b" call resolve", b" call patch",
                     b"symbols:", b"culprit:", b"where:", b"value:"):
            self.assertIn(text, asm)
        self.assertIn(LINK_OBJECT, obj)
        self.assertEqual(len(image) % 512, 0)

    def test_grants_and_record_bounds(self):
        asm = self.translate()[0]
        self.assertEqual(run(asm, record=launch((GRANTS[0], GRANTS[2]))),
                         (1, b"", b"copy needs input\r\n"))
        self.assertEqual(run(asm, record=launch(GRANTS[:2])), (1, b"", b"copy needs output\r\n"))
        self.assertEqual(run(asm, b"x", record=launch(GRANTS[1:])), (0, b"x", b""))
        self.assertEqual(run(asm, b"x", record=launch(())), (1, b"", b""))
        for offset, value in ((0, 0), (4, 1), (8, 95), (12, 1), (32, 4), (32, 2), (36, 1),
                              (40, 1), (44, 1), (48, 0), (52, 0), (56, 1), (60, 0),
                              (72, 2), (76, 0), (88, 1), (92, 0)):
            with self.subTest(offset=offset):
                bad = bytearray(launch())
                pack_into("<I", bad, offset, value)
                self.assertEqual(run(asm, record=bad), (1, b"", b""))
        duplicate = launch((*GRANTS[:2], (3, OUTPUT, 2, 0x80100)))
        aliased = launch((*GRANTS[:2], (2, LOG, 2, 0x80100)))
        for bad in (b"", launch()[:47], launch()[:95], duplicate, aliased):
            self.assertEqual(run(asm, b"private", record=bad), (1, b"", b""))

    def test_full_and_invalid_transfers(self):
        asm = self.translate()[0]
        data = b"//\0\x1d\xff"
        self.assertEqual(run(asm, data, capacity=3), (2, data[:3], b"copy output full\r\n"))
        self.assertEqual(run(asm, data, capacity=0, log_capacity=3), (2, b"", b"cop"))
        for handle, action in ((INPUT, b"read"), (OUTPUT, b"write")):
            for bad in ((0, 0), (0, 2), (1, 0), (3, 1), (2, 1)):
                self.assertEqual(run(asm, data, fault=(handle, *bad)),
                                 (2, b"", b"copy " + action + b" failed\r\n"))
        self.assertEqual(run(asm, data, capacity=len(data)), (0, data, b""))

    def test_invalid_source_is_never_published(self):
        invalid = [b"", b"\0", b"/*", b"long read_byte(long x);", b"long write_byte(void);",
                   b"long have_log(long x);", b"long write_log_byte(void);",
                   b"long read_byte(void) { return 7; }", b"long stream_main(long i) {return i;}",
                   b"long stream_main(void) {long while = 2; return while;}",
                   b"long stream_main(void) {return 1--2;}", b"x" * (496*1024+1),
                   b"long stream_main(void) {return " + b"("*66 + b"1" + b")"*66 + b";}",
                   COPY + LINEAR, COPY.replace(b"long read_byte(void);", b""),
                   COPY.replace(b"if (status)", b"if (status == )"),
                   COPY.replace(b"return byte;", b"return byte / 2;"),
                   COPY.replace(b"copy read failed", b"bad\\x1b"),
                   COPY.replace(b"copy read failed", b"X"*100000),
                   COPY.replace(b"byte)", b"byte, long y)"), COPY.replace(b"long status", b"int status")]
        for index, source in enumerate(invalid):
            with self.subTest(index=index):
                assembly, log = self.invoke("cc", source, 1)
                self.assertEqual(assembly, b"")
                self.assertRegex(log, rb"^error at line [1-9][0-9]*, byte [0-9]+ - .+\r\narena=")

    def test_physical_lines_in_comments(self):
        for ending in (b"\\\n", b"\\\r\n", b"\\ \t\n", b"\r"):
            source = (b"long program_main(void) { long x = 1; // comment " + ending +
                      b"x = 2;\nreturn x; }")
            assembly, log = self.invoke("cc", source, 1)
            self.assertEqual(assembly, b"")
            self.assertIn(b"error at line 1", log)

    def test_output_failure_and_retry(self):
        expected, _ = self.invoke("cc", COPY)
        for capacity in (0, 9, len(expected)-1):
            prefix, log = self.invoke("cc", COPY, 1, capacity)
            self.assertEqual(prefix, expected[:capacity])
            self.assertIn(b"output full", log)
        self.assertEqual(self.invoke("cc", COPY, 2, log=4), (expected, b"aren"))
        self.assertEqual(self.invoke("cc", COPY, capacity=len(expected))[0], expected)

    def test_repeat_build(self):
        with TemporaryDirectory() as folder:
            out = Path(folder)
            files = [out / name for name in ("CC.EXE", "manifest.json")]
            builder.publish(out)
            image, record = [p.read_bytes() for p in files]
            builder.publish(out)
            self.assertEqual([p.read_bytes() for p in files], [image, record])
            manifest = json.loads(record)
            self.assertEqual(manifest["experiment"], "ccstream")
            self.assertEqual(manifest["file"], "CC.EXE")
            self.assertEqual(manifest["bytes"], len(image))
            self.assertEqual(manifest["sha256"], sha256(image).hexdigest())
            self.assertEqual(manifest["source_sha256"], sha256(builder.SOURCE.read_bytes()).hexdigest())
            seed.check_program(image, seed.PORT.cpu, builder.SOURCE)


if __name__ == "__main__":
    unittest.main(verbosity=2)
