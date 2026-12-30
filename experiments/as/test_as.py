"""Build, stream, encode and link on the host. See Core #72, #74 and #75 for Q35.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
import json
import os
from pathlib import Path
from struct import pack, unpack_from
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import build_as as builder
from build_as import seed
from tools.build.linkage import _symbols

SPACE = 128 * 1024
SOURCE_SPACE = 448 * 1024
HAND = b".text\n.globl program_main\nprogram_main:\n movq $42, %rax\n retq\n"
CALLER = b"""\
.text
.globl program_main
.extern callee
program_main:
 call callee
 retq
.rdata
 .quad callee+8
.data
 .quad callee-4
.bss
 .zero 16
"""


def sections(pe):
    """Read section VA, extent and raw bytes from a fixed PE32+ link."""
    header, = unpack_from("<I", pe, 60)
    count, = unpack_from("<H", pe, header + 6)
    opt = header + 24
    base, = unpack_from("<Q", pe, opt + 24)
    result = {}
    for i in range(count):
        name, size, rva, raw, file = unpack_from("<8s4I", pe, opt + 240 + 40*i)
        result[name.rstrip(b"\0")] = (base + rva, size, pe[file:file+min(size, raw)])
    return result


class AssemblerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.host = Path(folder.name) / "host-as"
        subprocess.run([seed.PORT.cpu.compiler()[0], "-std=c23", "-Wall", "-Wextra", "-Werror",
                        "-O2", "-iquote", seed.CORE / seed.ENTRY.parent,
                        builder.SOURCE, builder.HERE / "host_streams.c", "-o", cls.host],
                       check=True)

    def assemble(self, source, status=0, capacity=SPACE, log=512):
        proc = subprocess.run([self.host, str(capacity), str(log)], input=source, capture_output=True)
        self.assertEqual(proc.returncode, status, proc.stderr)
        if status:
            return proc.stdout, proc.stderr
        self.assertEqual(proc.stderr, b"assembled\r\n")
        return proc.stdout

    def reject(self, source, reason):
        obj, diagnostic = self.assemble(source, 1)
        self.assertEqual(obj, b"")
        self.assertRegex(diagnostic, rb"^line [1-9][0-9]*, column [1-9][0-9]*: .+\r\n$")
        self.assertIn(reason, diagnostic)

    def test_compiler_forms(self):
        source = b"""\
.text
.globl scale
scale:
 pushq %rbp
 movq %rsp, %rbp
 subq $256, %rsp
 movq %rdi, -8(%rbp)
 movq -8(%rbp), %rax
 subq $16, %rsp
 movq %rax, (%rsp)
 movq $3, %rax
 movq %rax, %rcx
 movq (%rsp), %rax
 addq $16, %rsp
 imulq %rcx, %rax
 leave
 retq
.globl program_main
program_main:
.L0:
 cmpq %rcx, %rax
 setl %al
 movzbq %al, %rax
 testq %rax, %rax
 je .L1
 movq %rax, %rdi
 call scale
 addq %rcx, %rax
 subq %rcx, %rax
 negq %rax
 jmp .L0
.L1:
 retq
"""
        first = bytes.fromhex("55 4889e5 4881ec00010000 48897df8 488b45f8 4883ec10 48890424 "
                              "48c7c003000000 4889c1 488b0424 4883c410 480fafc1 c9 c3")
        second = bytes.fromhex("4839c8 0f9cc0 480fb6c0 4885c0 0f8416000000 4889c7 "
                               "e800000000 4801c8 4829c8 48f7d8 e9d7ffffff c3")
        obj = self.assemble(source)
        end = 100 + len(first) + len(second)
        self.assertEqual(obj[100:end], first + second)
        self.assertEqual(unpack_from("<IIH", obj, end+16), (len(first)+23, 0, 4))
        self.assertEqual(unpack_from("<I", obj, end+26+18+8)[0], len(first))

    def test_operands_and_boundaries(self):
        cases = (
            ("movq $-2147483648, %rbx", "48c7c300000080"),
            ("movq $2147483647, %rax", "48c7c0ffffff7f"),
            ("movq %rcx, -128(%rbp)", "48894d80"),
            ("movq -129(%rbp), %rdx", "488b957fffffff"),
            ("movq (%rbp), %rsi", "488b7500"),
            ("movq 127(%rsp), %rdi", "488b7c247f"),
            ("movq %rax, 128(%rsp)", "4889842480000000"),
            ("movq -2147483648(%rsp), %rax", "488b842400000080"),
            ("addq $127, %rsi", "4883c67f"),
            ("subq $-129, %rbx", "4881eb7fffffff"),
            ("cmpq $-128, %rcx", "4883f980"),
            ("popq %rdx", "5a"),
            ("movl %eax, %eax", "89c0"),
            ("movl %edx, %esi", "89d6"),
            ("movl %eax, -12(%rbp)", "8945f4"),
            ("movl -12(%rbp), %ecx", "8b4df4"),
            ("movzbq (%rcx), %rax", "480fb601"),
            ("movzbq (%rsp), %rsi", "480fb63424"),
            ("movzbq (%rbp), %rdx", "480fb65500"),
            ("movzbq -1(%rbp), %rax", "480fb645ff"),
            ("shlq $32, %rdx", "48c1e220"),
            ("shlq %cl, %rax", "48d3e0"),
            ("shrq %cl, %rdx", "48d3ea"),
            ("orq %rdx, %rcx", "4809d1"),
            ("movq (%rax), %rcx", "488b08"),
            ("movl (%rcx), %edx", "8b11"),
            ("movl (%rdi), %edi", "8b3f"),
            ("movslq %edx, %rcx", "4863ca"),
            ("divl %ecx", "f7f1"),
            ("movl %edx, (%rax)", "8910"),
            ("movq %rax, (%rcx)", "488901"),
            ("movb %al, (%rcx)", "8801"),
            ("movb %dl, (%rcx)", "8811"),
            ("movb %sil, (%rax)", "408830"),
            ("movb %al, -1(%rbp)", "8845ff"),
            ("setge %al", "0f9dc0"),
            ("setb %al", "0f92c0"),
            ("setae %al", "0f93c0"),
            ("setbe %al", "0f96c0"),
            ("seta %al", "0f97c0"),
            ("jl f", "0f8c00000000"),
            ("jge f", "0f8d00000000"),
            ("jle f", "0f8e00000000"),
            ("jg f", "0f8f00000000"),
            ("sete %al", "0f94c0"),
            ("setle %al", "0f9ec0"),
            ("setg %al", "0f9fc0"),
            ("jbe below", "0f8600000000"),
            ("below:", ""),
            ("setne %al", "0f95c0"),
            ("jae here", "0f8300000000"),
            ("here:", ""),
            ("notq %rcx", "48f7d1"),
            ("andq %rcx, %rax", "4821c8"),
            ("jne local", "0f8500000000"),
            ("local:", ""),
            ("ret", "c3"),
        )
        text = "".join("\t" + line + "\t# note\r\n" for line, _ in cases)
        data = self.assemble(b".section .text\n.globl f\nf:\n" + text.rstrip().encode())
        expected = bytes.fromhex("".join(code for _, code in cases))
        self.assertEqual(data[100:100+len(expected)], expected)

    def test_read_only_address(self):
        unit = HAND + b" leaq bytes(%rip), %rcx\n.rdata\nbytes:\n .byte 0\n .byte 255\n"
        obj = self.assemble(unit)
        table, = unpack_from("<I", obj, 8)
        raw, fixup = unpack_from("<II", obj, 40)
        self.assertEqual(obj[raw+8:raw+17], bytes.fromhex("488d0d 00000000 00ff"))
        self.assertEqual(unpack_from("<IIH", obj, fixup), (11, 1, 4))
        self.assertEqual(unpack_from("<8sIhHBB", obj, table+18), (b"bytes\0\0\0", 0, 2, 0, 3, 0))
        for tail, reason in (
                (b"leaq program_main(%rip), %rcx", b"data address"),
                (b"leaq x(%rax), %rcx", b"name(%rip)"),
                (b"leaq x(%rip), %rax\n.extern x", b"data address"),
                (b"shlq $64, %rax", b"out of range"),
                (b"shrq %rax, %rcx", b"%cl"),
                (b"movb %al, (%rsp)", b"byte store"),
                (b"movl %edx, (%rsp)", b"invalid operands"),
                (b"movl %edx, (%rdi)", b"invalid operands"),
                (b".rdata\n.byte 256", b"out of range"),
                (b".rdata\n.byte -1", b"out of range"),
                (b".byte 0", b"misplaced directive")):
            with self.subTest(tail=tail):
                self.reject(HAND + tail, reason)

    def test_stream_forms(self):
        source = b"""\
.text
.globl program_main
program_main:
 movl (%rdi), %eax
 movl 48(%rdi), %ecx
 movl -129(%rdi), %eax
 movq (%rbx), %rax
 movq -128(%rbx), %rcx
 movq 128(%rbx), %rax
 movq $1, %r8
 int $129
 movq %r8, %rcx
loop:
 jb done
 ja loop
done:
 retq
 ja program_main
"""
        code = bytes.fromhex("8b07 8b4f30 8b877fffffff 488b03 488b4b80 488b8380000000 "
                             "49c7c001000000 cd81 4c89c1 0f8206000000 0f87f4ffffff "
                             "c3 0f8700000000")
        obj = self.assemble(source)
        end = 100 + len(code)
        self.assertEqual(obj[100:end], code)
        self.assertEqual(obj[end:end+16], b"MD0-SYSV-LP64-NR")
        self.assertEqual(unpack_from("<IIH", obj, end+16), (len(code)-4, 0, 4))

    def test_stream_diagnostics(self):
        for instruction, reason in (
                (b"movl (%rdi), %rax", b"invalid operands"),
                (b"movl (%rbx), %eax", b"invalid operands"),
                (b"movl 2147483648(%rdi), %eax", b"integer out of range"),
                (b"movq (%rdi), %rax", b"invalid operands"),
                (b"movq %rax, (%rbx)", b"invalid operands"),
                (b"movq %rax, (%rdi)", b"invalid operands"),
                (b"movq %rax, %r8", b"invalid operands"),
                (b"addq %r8, %rcx", b"invalid operands"),
                (b"int $128", b"expected $129"),
                (b"int 129", b"expected $129"),
                (b"int $385", b"integer out of range"),
                (b"jb gone", b"undefined symbol"),
                (b"ja data\n.data\ndata:\n.quad 1", b"outside .text")):
            with self.subTest(instruction=instruction):
                self.reject(HAND + instruction, reason)

    def test_external_object(self):
        # Check the whole object independently, including every zero/reserved byte.
        expected = pack("<HHIIIHH", 0x8664, 5, 0, 288, 2, 0, 0)
        for row in ((b".text", 6, 220, 258, 1, 0x60300020),
                    (b".rdata", 8, 226, 268, 1, 0x40400040),
                    (b".data", 8, 234, 278, 1, 0xc0400040),
                    (b".bss", 16, 0, 0, 0, 0xc0400080),
                    (b".mdabi", 16, 242, 0, 0, 0x100800)):
            expected += pack("<8s8xIII4xH2xI", *row)
        expected += bytes.fromhex("e800000000c3") + pack("<qq", 8, -4) + b"MD0-SYSV-LP64-NR"
        expected += pack("<IIH", 1, 1, 4) + pack("<IIH", 0, 1, 1) * 2
        expected += pack("<II4xH2xBB", 0, 4, 1, 2, 0)
        expected += pack("<8s8xBB", b"callee", 2, 0)
        expected += pack("<I", 17) + b"program_main\0"
        self.assertEqual(self.assemble(CALLER), expected)

    def test_two_object_link(self):
        # The build pin checks native objects. Its closed link inventory predates
        # compiler output, so the full checked guest proof belongs to Core #72.
        with TemporaryDirectory() as folder:
            caller, callee, linked = (Path(folder) / n for n in ("caller.obj", "callee.obj", "a.exe"))
            caller.write_bytes(self.assemble(CALLER))
            callee.write_bytes(self.assemble(b".text\n.globl callee\ncallee:\n movq $42, %rax\n retq"))
            for obj in (caller, callee):
                seed.check_object(obj.with_suffix(".s"), seed.PORT.cpu, obj)
            subprocess.run(seed.linker() + ["/entry:program_main", "/nodefaultlib", "/fixed",
                           "/base:0x40000000", "/subsystem:native", "/timestamp:0",
                           "/out:" + str(linked), caller, callee], check=True)
            pe = sections(linked.read_bytes())
        self.assertEqual(set(pe), {b".text", b".rdata", b".data"})
        address, _, code = pe[b".text"]
        target = code.index(bytes.fromhex("48c7c02a000000c3"))
        self.assertEqual(code[:6], b"\xe8" + pack("<i", target - 5) + b"\xc3")
        self.assertEqual(pe[b".rdata"][2], pack("<Q", address + target + 8))
        self.assertEqual(pe[b".data"][2][:8], pack("<Q", address + target - 4))
        self.assertEqual(pe[b".data"][1], 24)

    def test_sections_and_static_pointer(self):
        obj = self.assemble(b".data\n.quad item\n.bss\nitem:\n.zero 8\n.data\n"
                            b".quad -9223372036854775808\n.quad 18446744073709551615")
        self.assertEqual(obj[140:164], pack("<QqQ", 0, -(1 << 63), (1 << 64)-1))
        self.assertEqual(unpack_from("<IIH", obj, 180), (0, 0, 1))
        self.assertEqual(unpack_from("<8sIHHBB", obj, 190), (b"item\0\0\0\0", 0, 2, 0, 3, 0))

    def test_link_scope(self):
        # Core's object check and its closed link inventory have distinct roles.
        with TemporaryDirectory() as folder:
            obj = Path(folder) / "unit.obj"
            obj.write_bytes(self.assemble(b".text\nretq"))
            seed.check_object(obj, seed.PORT.cpu, obj)
            with self.assertRaisesRegex(ValueError, "invalid ordinary COFF"):
                _symbols(obj.read_bytes(), 0x8664, obj)
            self.assertEqual(_symbols(self.assemble(HAND), 0x8664, obj),
                             ({"program_main"}, set(), {}))
            self.assertEqual(_symbols(self.assemble(CALLER), 0x8664, obj),
                             ({"program_main"}, {"callee"}, {}))

    def test_virtual_storage_and_stack(self):
        # The second reservation reopens .bss at byte 131072. No raw data
        # belongs to .bss, so the request immediately follows the code.
        source = b".bss\n.zero 131072\n" + HAND + b".bss\n.stack 262144\n.zero 393216"
        obj = self.assemble(source)
        self.assertEqual(obj, self.assemble(b".stack 262144\n" + HAND + b".bss\n.zero 524288"))
        self.assertEqual(unpack_from("<HHIIIHH", obj), (0x8664, 4, 0, 212, 1, 0, 0))
        self.assertEqual(obj[60:100], pack("<8s8xI16xI", b".bss", 524288, 0xc0400080))
        self.assertEqual(obj[100:140], pack("<8s8xII12xI", b".mdstack", 8, 188, 0x100800))
        self.assertEqual(obj[140:180], pack("<8s8xII12xI", b".mdabi", 16, 196, 0x100800))
        self.assertEqual(obj[188:212], pack("<Q", 262144) + b"MD0-SYSV-LP64-NR")
        prefix, log = self.assemble(source, 1, capacity=len(obj)-1)
        self.assertEqual(prefix, obj[:-1])
        self.assertIn(b"output full", log)
        self.assertEqual(self.assemble(source, capacity=len(obj)), obj)

    def test_stack_diagnostics(self):
        for declaration, reason in (
                (b".stack", b"expected decimal integer"),
                (b".stack -4096", b"integer out of range"),
                (b".stack 0", b"stack size"),
                (b".stack 4095", b"stack size"),
                (b".stack 4097", b"stack size"),
                (b".stack 262145", b"integer out of range"),
                (b".stack 18446744073709551616", b"integer out of range"),
                (b".stack 4096\n.stack 4096", b"duplicate stack"),
                (b".stack 4096\n.data\n.stack 16384", b"duplicate stack"),
                (b".stack 4096 8192", b"trailing input"),
                (b".section .mdstack", b"unknown section"),
                (b".mdstack", b"misplaced directive")):
            with self.subTest(declaration=declaration):
                self.reject(HAND + declaration, reason)
        self.reject(b".stack 4096", b"empty object")

    def test_diagnostics(self):
        for source, reason in (
                (b"", b"empty object"),
                (HAND + b"\0", b"zero byte in source"),
                (HAND + b"jmp gone", b"line 6, column 5: undefined symbol"),
                (HAND + b" nop", b"line 6, column 2: unknown instruction"),
                (HAND + b"retq more", b"trailing input"),
                (HAND + b"program_main:", b"duplicate"),
                (HAND + b".extern program_main", b"conflicting"),
                (HAND + b".section .mdabi", b"unknown section"),
                (HAND + b".section ret", b"unknown section"),
                (HAND + b"call x\n.data\nx:\n.quad 5", b"outside .text"),
                (HAND + b"movq $2147483648, %rax", b"column 7: integer out of range"),
                (HAND + b"movq -2147483649(%rbp), %rax", b"integer out of range"),
                (HAND + b"andq $0, %rax", b"expected register"),
                (HAND + b"notq (%rsp)", b"expected register"),
                (HAND + b"movl %eax, %rax", b"32-bit register"),
                (HAND + b"addq %eax, %rax", b"64-bit register"),
                (HAND + b"movq (%rbp), (%rsp)", b"invalid operands"),
                (HAND + b"movq %rdi, 4(%rax)", b"expected %rsp"),
                (HAND + b"movl %eax, (%rdi)", b"invalid operands"),
                (HAND + b"divl %edx", b"expected %ecx"),
                (HAND + b"movq %rax %rcx", b"expected ','"),
                (HAND + b"setl %rax", b"invalid operand"),
                (HAND + b".data\n.quad 18446744073709551616", b"integer out of range"),
                (HAND + b".data\n.quad program_main+9223372036854775808", b"integer out of range"),
                (HAND + b".bss\n.quad 5", b"misplaced directive"),
                (HAND + b".bss\n.zero -1", b"integer out of range"),
                (HAND + b".data\nretq", b"outside .text")):
            with self.subTest(source=source):
                self.reject(source, reason)

    def test_workspace(self):
        full = HAND + b"#" + b"x" * (SOURCE_SPACE - len(HAND) - 1)
        self.assertEqual(self.assemble(full), self.assemble(HAND))
        self.reject(full + b"x", b"input limit")
        names = b"".join(f"s{i}:\n".encode() for i in range(2047))
        self.assemble(HAND + names + b"retq")
        self.reject(HAND + names + b"x:\nretq", b"symbol limit")
        self.reject(HAND + b"x"*128 + b":\nretq", b"name too long")
        calls = HAND + b"call program_main\n" * 4096
        self.assemble(calls)
        self.reject(calls + b"call program_main", b"fixup limit")
        self.reject(HAND + b".bss\n.zero 786432\n.zero 1", b"section limit")
        self.reject(HAND + b".bss\n.zero 786433", b"integer out of range")
        self.reject(HAND + b".bss\n.zero 4294967296", b"integer out of range")
        for section in (b".data", b".rdata"):
            self.reject(HAND + section + b"\n.zero 131072\n.zero 1", b"section limit")
            self.reject(HAND + section + b"\n.zero 131073", b"integer out of range")
        self.assertEqual(len(self.assemble(b".data\n.globl x\nx:\n.zero 130934")), SPACE)
        self.reject(b".data\n.globl x\nx:\n.zero 130935", b"object limit")
        # The stack request costs one 40-byte row and eight bytes of data.
        prelude = b".stack 4096\n.bss\n.zero 786432\n.data\n.globl x\nx:\n.zero "
        self.assertEqual(len(self.assemble(prelude + b"130846")), SPACE)
        self.reject(prelude + b"130847", b"object limit")

    def test_output_capacity_and_clean_retry(self):
        expected = self.assemble(HAND)
        for capacity in (0, 1, len(expected)-1):
            partial, diag = self.assemble(HAND, 1, capacity=capacity)
            self.assertEqual(partial, expected[:capacity])
            self.assertIn(b"output full", diag)
        self.assertEqual(self.assemble(HAND, 2, log=5), (expected, b"assem"))
        self.assertEqual(self.assemble(HAND, capacity=len(expected)), expected)

    def test_program_record_counts_toward_object_limit(self):
        # Three section rows, RET, the program record and an empty string table.
        head = b".role program\n.text\nretq\n.data\n.zero "
        space = SPACE - (20 + 3*40 + 1 + 32 + 4)
        source = head + str(space).encode()
        full = self.assemble(source)
        self.assertEqual(len(full), SPACE)
        self.reject(head + str(space+1).encode(), b"object limit")
        self.assertEqual(self.assemble(source), full)


class BuildTests(unittest.TestCase):
    def test_failed_manifest_preserves_published_pair(self):
        with TemporaryDirectory() as folder:
            output = Path(folder)
            files = [output / name for name in ("AS.EXE", "manifest.json")]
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
            files = [output / name for name in ("AS.EXE", "manifest.json")]
            builder.publish(output)
            image, record = before = [path.read_bytes() for path in files]
            builder.publish(output)
            self.assertEqual([path.read_bytes() for path in files], before)
            manifest = json.loads(record)
            self.assertEqual(manifest["bytes"], len(image))
            self.assertEqual(manifest["sha256"], sha256(image).hexdigest())
            self.assertEqual(manifest["source_sha256"], sha256(builder.SOURCE.read_bytes()).hexdigest())
            self.assertEqual(manifest["file"], "AS.EXE")
            self.assertEqual(manifest["core"], seed.CORE_REV)
            self.assertEqual(manifest["experiment"], "as")
            seed.check_program(image, seed.PORT.cpu, builder.SOURCE)
            missing = str(output / "missing-linker")
            with patch.dict(os.environ, LLD_LINK=missing), self.assertRaises(FileNotFoundError) as error:
                builder.publish(output)
            self.assertEqual(error.exception.filename, missing)
            self.assertEqual([path.read_bytes() for path in files], before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
