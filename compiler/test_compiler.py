"""Exercise the public input and output streams of the native compiler.

See compiler/README.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
from hashlib import sha256
from pathlib import Path
import re
import subprocess
from struct import pack, unpack_from
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "experiments/ccstream"))
from bootstrap_test import BootstrapTools, builder, check_arena
from ld.direct import PROGRAM, RECORD, counted
from filter_host import FilterChecks
from header_host import HeaderChecks
from cases import pairs
import charmap_proof as charmap
import ordinary
import source_parts
from external import CALLS, inspect_call, limits, reference_image, refusals
from compiler_stack import (DEPTH, ENTRY, EXPRESSION, IMAGE, STACK_BYTES, TEXT_BYTES,
                            compiler_bound, fixed_bound, fixed_pair, nested_call, read_trace,
                            runtime_symbol_address)
import model
import expression_fixture
import output_fixture
import scanner_fixture
import workspace
from workspace_host import WorkspaceChecks


class Compiler(HeaderChecks, WorkspaceChecks, FilterChecks, BootstrapTools):
    @classmethod
    def build_tools(cls, flags):
        cls.source = cls.work / "cc.c"
        source_parts.write_source(cls.source)
        super().build_tools(flags)
        subprocess.run([*flags, HERE / "check_ir.c",
                        "-o", cls.work / "check-ir"], check=True)

    def image(self, assembly):
        obj, _ = self.invoke("as", assembly, 128 * 1024)
        image, _ = self.invoke("ld", obj, 96 * 1024)
        builder.seed.check_program(image, builder.seed.PORT.cpu, self.source)
        return image

    def clang_ir(self, source):
        return subprocess.check_output(
            [builder.seed.PORT.cpu.compiler()[0], "-std=c23", "-ffreestanding", "-mno-red-zone",
             "-target", "x86_64-unknown-none-elf", "-O2", "-S", "-emit-llvm",
             "-x", "c", "-", "-o", "-"], input=source)

    def test_stage_zero_builds_compiler_and_assembler_accepts_its_first_program(self):
        source = self.source.read_bytes()
        assembly, log = self.invoke("cc", source, 448 * 1024)
        check_arena(source, assembly, log, "seed")
        self.assertEqual(sha256(self.image(assembly)).hexdigest(), IMAGE)
        source = b"long program_main(void) { return 29; }\n"
        assembly, _ = self.invoke("bootstrap", source, 4096)
        self.image(assembly)
        self.assertIn(b"movq $29, %rax", assembly)

    def test_native_assembler_accepts_compiler_calculations(self):
        source = (HERE / "arithmetic.c").read_bytes()
        assembly, _ = self.invoke("bootstrap", source, 32768)
        self.invoke("as", assembly, 128 * 1024)

    def test_division_requires_unsigned_int_after_conversions(self):
        for t in (b"int", b"unsigned short", b"long", b"unsigned long"):
            for operator in (b"/", b"%"):
                with self.subTest(t=t, operator=operator):
                    source = b"long f(" + t + b" x) { return x " + operator + b" 2; }"
                    result = self.invoke("bootstrap", source, 32768, 4096, 1)
                    self.assertEqual(result, (b"", b"byte %d - unsigned int division required\r\n"
                                              % source.index(operator)))

    def test_right_shift_requires_unsigned_promoted_left_operand(self):
        for t in (b"int", b"long", b"unsigned short"):
            with self.subTest(t=t):
                source = b"long f(" + t + b" x) { return x >> 1u; }"
                result = self.invoke("bootstrap", source, 32768, 4096, 1)
                self.assertEqual(result, (b"", b"byte %d - unsigned right shift required\r\n"
                                          % source.index(b">>")))

    def test_fixed_frame_stack_limit(self):
        fit, over = fixed_pair(16352), fixed_pair(16368)
        self.assertEqual(fixed_bound(fit, 16384), 16384)
        with self.assertRaisesRegex(ValueError, "16400 bytes"):
            fixed_bound(over, 16384)
        self.image(fit)

    def test_compiler_stack_bound_and_nested_input(self):
        assembly, _ = self.invoke("cc", self.source.read_bytes(), 448 * 1024)
        # An omitted SUB would hide a function from the fixed-frame walk.
        prologues = re.findall(rb"(?m)^(\w+):\n pushq %rbp\n movq %rsp, %rbp\n", assembly)
        framed = re.findall(rb"(?m)^(\w+):\n pushq %rbp\n movq %rsp, %rbp\n subq ", assembly)
        self.assertEqual(prologues, framed)
        self.assertEqual(compiler_bound(assembly, STACK_BYTES), STACK_BYTES)
        with self.assertRaisesRegex(ValueError, "stack budget"):
            compiler_bound(assembly, STACK_BYTES-1)
        with self.assertRaisesRegex(ValueError, "review"):
            compiler_bound(assembly.replace(b"subq $16", b"subq $32", 1), 16384)
        source = nested_call(DEPTH)
        saved = self.invoke("bootstrap", source, 32768)
        self.assertEqual(saved[0].count(b" call f\n"), 1)
        self.assertEqual(self.invoke("bootstrap", nested_call(DEPTH+1), 32768, 4096, 1),
                         (b"", b"byte 68 - nesting limit\r\n"))
        self.assertEqual(self.invoke("bootstrap", source, 32768), saved)

    def test_compiler_runtime_expression_address_from_native_symbols(self):
        assembly, _ = self.invoke("cc", self.source.read_bytes(), 448 * 1024)
        marker = b"\n.globl expression\nexpression:\n"
        marked = assembly.replace(b"\nexpression:\n", marker, 1)
        self.assertEqual(marked.count(marker), 1)
        plain_object, _ = self.invoke("as", assembly, 128 * 1024)
        marked_object, _ = self.invoke("as", marked, 128 * 1024)
        plain_image, _ = self.invoke("ld", plain_object, 96 * 1024)
        marked_image, _ = self.invoke("ld", marked_object, 96 * 1024)
        self.assertEqual(marked_image, plain_image)
        self.assertEqual(runtime_symbol_address(marked_object, marked_image,
                                                b"expression", b"program_main"),
                         EXPRESSION)

        table, count = unpack_from("<II", marked_object, 8)
        strings = table + count * 18
        name = marked_object.index(b"expression\0", strings) - strings
        rows = [table + i * 18 for i in range(count)
                if marked_object[table+i*18:table+i*18+8] == pack("<II", 0, name)]
        self.assertEqual(len(rows), 1)
        row = rows[0]

        def changed(at, data):
            return marked_object[:at] + data + marked_object[at+len(data):]

        string_bytes, = unpack_from("<I", marked_object, strings)
        malformed = (
            ("value", changed(row+8, pack("<I", 0xffffffff)), "code symbol bounds"),
            ("auxiliary", changed(row+17, b"\xff"), "auxiliary bounds"),
            ("truncated", marked_object[:strings+3], "symbol bounds"),
            ("name", changed(row+4, pack("<I", string_bytes)), "symbol name bounds"),
        )
        for label, obj, why in malformed:
            with self.subTest(malformed=label), self.assertRaisesRegex(ValueError, why):
                runtime_symbol_address(obj, marked_image, b"expression", b"program_main")

    def test_compiler_stack_trace_needs_a_complete_user_run(self):
        def sample(pc, sp):
            return (b"RAX=0000000000000000\n" + f"RSI=0 RSP={sp:016x}\n".encode()
                    + f"RIP={pc:016x} RFL=0 CPL=3 II=0\nEFER=0000000000000d00\n".encode())

        entry, top = 0x40001000, 0x4001b000
        start, deep, end = sample(entry, top), sample(entry+48, top-STACK_BYTES), sample(entry+5, top)
        good = start+deep+end
        self.assertEqual(read_trace(good, top, 4096)["observed_bytes"], STACK_BYTES)
        for bad in (b"", start+end, deep+end, start+deep, good[:-1], good+good, start+good,
                    start+sample(entry+TEXT_BYTES, top-8)+end, start+sample(entry+48, top-7)+end,
                    good.replace(b"RAX=0", b"RAX=X"), start+deep+sample(entry+5, top-8),
                    good.replace(b"CPL=3", b"CPL=0"), start+sample(entry+48, top+8)+end,
                    start+sample(entry+48, top-4104)+end, good.replace(b"RSP=", b"XXX=")):
            with self.subTest(data=bad), self.assertRaises(ValueError):
                read_trace(bad, top, 4096)

    def test_compiler_stack_trace_repeated_call_sample(self):
        top = 0x40025000

        def sample(pc, sp):
            return (f"""RAX=0000000000000000 RBX=0000000000000001 RCX=0000000000000002 RDX=0000000000000003
RSI=0000000000000004 RDI=0000000000000005 RBP=0000000000000006 RSP={sp:016x}
R8 =0000000000000008 R9 =0000000000000009 R10=000000000000000a R11=000000000000000b
R12=000000000000000c R13=000000000000000d R14=000000000000000e R15=000000000000000f
RIP={pc:016x} RFL=00000202 [-------] CPL=3 II=0 A20=1 SMM=0 HLT=0
ES =0000 0000000000000000 00000000 00000000
CS =0033 0000000000000000 ffffffff 00affb00 DPL=3 CS64 [-RA]
SS =002b 0000000000000000 ffffffff 00cff300 DPL=3 DS   [-WA]
DS =0000 0000000000000000 00000000 00000000
FS =0000 0000000000000000 00000000 00000000
GS =0000 0000000000000000 00000000 00000000
LDT=0000 0000000000000000 00000000 00008200 DPL=0 LDT
TR =0018 0000000000100000 00000067 00008900 DPL=0 TSS64-avl
GDT=     0000000000101000 00000037
IDT=     0000000000102000 00000fff
CR0=8001003b CR2=0000000000000000 CR3=0000000000103000 CR4=00000668
DR0=0000000000000000 DR1=0000000000000000 DR2=0000000000000000 DR3=0000000000000000
DR6=00000000ffff0ff0 DR7=0000000000000400
CCS=0000000000000000 CCD=0000000000000012 CCO=EFLAGS
EFER=0000000000000d00
""").encode()

        start = sample(ENTRY, top)
        again = start.replace(b"CCD=0000000000000012", b"CCD=123456789abcdef0")
        body = sample(ENTRY+48, top-8) + sample(EXPRESSION, top-392)
        end = sample(ENTRY+5, top)
        for repeats in range(3):
            data = start + again*repeats + body + end
            self.assertEqual(read_trace(data, top, 4096),
                             dict(samples=4+repeats, entry_repeats=repeats, top=top,
                                  lowest_rsp=top-392, observed_bytes=392, expression_entries=[392]))

        def refuse(data):
            with self.assertRaises(ValueError):
                read_trace(data, top, 4096)

        refuse(start + again[:100] + body + end)
        for bad in (start+again, start+again+end, start+body+again+end, start+again+body+start+end,
                    start+sample(ENTRY+1, top)+body+end, start+sample(ENTRY+1, top-8)+body+end,
                    start+sample(ENTRY+48, top)+body+end, start+sample(ENTRY, top+8)+body+end,
                    start+again+body+end+end, start+again+body+end+start, start+again+body,
                    start+sample(ENTRY, top-8)+body+end, start+again+body+sample(ENTRY+5, top-8)):
            refuse(bad)
        for field in (b"RAX=", b"RBX=", b"RCX=", b"RDX=", b"RSI=", b"RDI=", b"RBP=",
                      b"R8 =", b"R9 =", b"R10=", b"R11=", b"R12=", b"R13=", b"R14=", b"R15=",
                      b"RFL=", b"FS =", b"CR3=", b"DR6=", b"CCS=", b"EFER="):
            with self.subTest(field=field):
                changed = again.replace(field+b"0", field+b"1")
                self.assertNotEqual(changed, again)
                refuse(start+changed+body+end)
                refuse(start+again+changed+body+end)
        for old, new in ((b"CCO=EFLAGS", b"CCO=ADDQ"), (b"CCD=0", b"CCD=x"),
                         (b"CCD=0", b"CCD="), (b"RFL=0", b"RFL="), (b"R11=", b"R10="),
                         (b"R15=0", b"R15=x"), (b"R8 =", b""), (b"II=0", b"II="),
                         (b"CCS=", b"CCS=0000000000000000 CCS="), (b"CS =", b"DS =")):
            with self.subTest(old=old, new=new):
                bad = start.replace(old, new)
                self.assertNotEqual(bad, start)
                refuse(bad+bad+body+end)
                refuse(bad+again+body+end)
                refuse(start+bad+body+end)

    def test_first_error_has_one_physical_byte_location_and_no_assembly(self):
        prefix = b"long program_main(void) { return "
        previous = b"static long f(void) { return 3; }\r\n"
        cases = [
            (prefix + b"\xff", len(prefix), "invalid byte"),
            (b"\n/*", 1, "unterminated comment"),
            (prefix + b"4294967296u; }", len(prefix), "literal overflow"),
            (prefix + b"'ab'; }", len(prefix), "malformed character literal"),
            (prefix + b"1--2; }", len(prefix) + 1, "unsupported operator"),
            (prefix + b"a"*32, len(prefix), "identifier limit"),
            (prefix + b"("*24 + b"0" + b")"*24 + b"; }", len(prefix)+24, "nesting limit"),
            (previous + b"long if(void) {return 5;}", len(previous)+5, "expected identifier"),
            (previous + prefix + b"missing; }", len(previous)+len(prefix), "unknown name"),
            (b" " * (workspace.SPACE + 1), workspace.SPACE, "workspace full"),
        ]
        for source, at, why in cases:
            with self.subTest(reason=why):
                result = self.invoke("bootstrap", source, 32768, 4096, 1)
                self.assertEqual(result, (b"", f"byte {at} - {why}\r\n".encode()))

    def test_stream_failures_and_retry(self):
        source = (HERE / "witness.c").read_bytes()
        original = self.invoke("bootstrap", source, 32768)
        assembly, log = original
        for role in (1, 2, 3):
            self.assertEqual(self.invoke("bootstrap", source, 32768, 4096, 2, 9999, role),
                             (b"", b""))
        self.assertEqual(self.invoke("bootstrap", source, 32768, 4096, 1, 9),
                         (b"", b"byte 9 - read failed\r\n"))
        self.assertEqual(self.invoke("bootstrap", source, len(assembly)-1, 4096, 1),
                         (assembly[:-1], f"byte {len(source)} - output full\r\n".encode()))
        _, short = self.invoke("bootstrap", source, 32768, len(log)-1, 2)
        self.assertEqual(short, log[:-1])
        self.assertEqual(self.invoke("bootstrap", source, 32768), original)

    def test_resolved_call_no_longer_requires_source(self):
        caller = ordinary.REQUEST + ordinary.CALLER
        normal, evidence = self.invoke("bootstrap", caller, 32768)
        observed = subprocess.run([self.work / "check-ir", caller], capture_output=True,
                                  timeout=10, check=True)
        self.assertEqual(observed.stdout, normal)
        self.assertEqual(observed.stderr, evidence[:evidence.index(b"source=")])
        self.assertIn(b"external helper byte=85 argument=long result=long\r\n", observed.stderr)
        obj, _ = self.invoke("as", observed.stdout, 4096)
        self.assertEqual(obj, ordinary.expected_object(ordinary.CALL, RECORD))

    def test_last_spelling_uses_all_31_bytes(self):
        prefix = b"".join(b"int f%d(void);" % n for n in range(29))
        imported, exported = b"n"*30 + b"a", b"n"*30 + b"b"
        prefix += b"long " + imported + b"(void);long "
        body = b"(void){return " + imported + b"();}"
        asm, _ = self.invoke("bootstrap", prefix + exported + body, 4096)
        self.assertIn(b".globl " + exported + b"\n.extern " + imported + b"\n", asm)
        self.assertIn(b" call " + imported + b"\n", asm)
        self.assertEqual(self.invoke("bootstrap", prefix + exported + b"x" + body, 4096, 4096, 1),
                         (b"", b"byte %d - identifier limit\r\n" % len(prefix)))

    def test_success_failure_and_retry_in_one_process(self):
        caller = ordinary.REQUEST + ordinary.CALLER
        other = (b"int helper(int x){return x ? x : 7;}\n"
                 b"long program_main(void){return helper(0);}")
        void_good = (b"static void stop(bool now){if(now)return;}"
                     b"long program_main(void){stop(false);stop(true);return 7;}")
        void_bad = void_good.replace(b"return;", b"return 1;")
        undeclared = ordinary.CALLER.split(b"\n", 1)[1]
        fit, over = next((a, b) for why, a, b in limits() if why == "IR limit")
        sequence = [(caller, 0), (undeclared, 1), (other, 0),
                    (void_good, 0), (void_bad, 1), (void_good, 0),
                    (fit, 0), (over, 1), (fit, 0)]
        sequence += [(src, 1) for _, src, _, _ in refusals()]
        sequence += [(other, 0), (caller, 1, 263), (caller, 2, 264, 5), (caller, 0)]
        # Compare every result and status with an independent fresh invocation.
        args = [self.work / "check-ir"]
        output, log = bytearray(), bytearray()
        for source, status, *room in sequence:
            capacity = room[0] if room else 32768
            diagnostics = room[1] if len(room) == 2 else 4096
            args.extend([f"{capacity},{diagnostics}", source])
            asm, messages = self.invoke("bootstrap", source, capacity, diagnostics, status)
            output.extend(asm)
            log.extend(messages + b"exit %d\n" % status)
        actual = subprocess.run(args, capture_output=True, timeout=10, check=True)
        self.assertEqual((actual.stdout, actual.stderr), (output, log))

    def test_void_returns_have_no_result_class_and_recover(self):
        source = (b"static void stop(bool now){if(now)return;}"
                  b"long program_main(void){stop(false);stop(true);return 7;}")
        assembly, evidence = self.invoke("bootstrap", source, 32768)
        self.assertIn(b"function stop expression=void frame=16 "
                      b"result=none argument=INTEGER helpers=0\r\n", evidence)
        self.assertEqual(assembly.count(b" call stop\n"), 2)
        self.assertEqual(model.run(assembly)[0], 7)

        for bad in (source.replace(b"return;", b"return 1;"),
                    source.replace(b"if(now)return;", b"return 1;")):
            with self.subTest(source=bad):
                at = bad.index(b"return 1") + len(b"return ")
                self.assertEqual(self.invoke("bootstrap", bad, 32768, 4096, 1),
                                 (b"", b"byte %d - void return value\r\n" % at))
                self.assertEqual(self.invoke("bootstrap", source, 32768),
                                 (assembly, evidence))

    def test_complete_output_helper_fixture_passes_native_as_and_ld(self):
        assembly, evidence = self.invoke("bootstrap", output_fixture.SOURCE, 32768)
        self.assertTrue(assembly.startswith(b".role program\n.text\n"))
        self.assertIn(b"function text expression=void ", evidence)
        self.assertNotIn(b"(%rax,%rcx)", assembly)
        self.assertIn(b" addq %rcx, %rax\n movzbq (%rax), %rax\n", assembly)
        obj, _ = self.invoke("as", assembly, 16384)

        runtime = (b"#pragma megados role program\n"
                   b"long stream_main(void);"
                   b"long write_byte(long c){return 0;}"
                   b"long write_log_byte(long c){return 0;}"
                   b"long program_main(void){return stream_main();}")
        support, _ = self.invoke("bootstrap", runtime, 4096)
        support_obj, _ = self.invoke("as", support, 4096)
        image, log = self.invoke("ld", counted(obj, support_obj), 16384)
        self.assertEqual(log, b"linked\r\n")
        builder.seed.check_program(image, builder.seed.PORT.cpu, output_fixture.HERE)

    def test_complete_scanner_fixture_passes_native_as_and_ld(self):
        compiler = self.work / "scanner-cc"
        cc = [builder.seed.PORT.cpu.compiler()[0], "-std=c23", "-Wall", "-Wextra",
              "-Werror", "-O2"]
        hosted = ["-DCC_HOSTED", "-DCC_HOST_SPACE=1048576", "-DCC_HOST_OUTPUT=524288",
                  "-DCC_HOST_LOG=65536", "-DCC_HOST_FUNCTIONS=32",
                  "-DCC_HOST_NODES=1024", "-DCC_HOST_DEPTH=24",
                  "-DCC_HOST_OBJECTS=32", "-DCC_HOST_STORAGE=786432"]
        subprocess.run([*cc, *hosted, HERE / "cc.c",
                        HERE.parent / "experiments/ld/bootstrap_host.c", "-o", compiler],
                       check=True)
        translated = subprocess.run([compiler, "524288", "65536"],
                                    input=scanner_fixture.SOURCE, capture_output=True,
                                    timeout=30, check=True)
        self.assertTrue(translated.stdout.startswith(b".role program\n.text\n"))
        self.assertIn(b"source=12727 assembly=108053 peak_nodes=824", translated.stderr)
        scanner_object, _ = self.invoke("as", translated.stdout, 128 * 1024)

        runtime = (b"#pragma megados role program\n"
                   b"long stream_main(void);"
                   b"long read_byte(void){return -1;}"
                   b"long write_byte(long c){return 0;}"
                   b"long write_log_byte(long c){return 0;}"
                   b"long program_main(void){return stream_main();}")
        support, _ = self.invoke("bootstrap", runtime, 4096)
        support_object, _ = self.invoke("as", support, 4096)
        self.assertEqual(fixed_bound(translated.stdout + support, 16384), 1952)
        image, log = self.invoke("ld", counted(scanner_object, support_object), 96 * 1024)
        self.assertEqual(log, b"linked\r\n")
        builder.seed.check_program(image, builder.seed.PORT.cpu, scanner_fixture.HERE)

    def test_complete_expression_fixture_passes_native_as_and_ld(self):
        compiler = self.work / "expression-cc"
        cc = [builder.seed.PORT.cpu.compiler()[0], "-std=c23", "-Wall", "-Wextra",
              "-Werror", "-O2"]
        hosted = ["-DCC_HOSTED", "-DCC_HOST_SPACE=1048576", "-DCC_HOST_OUTPUT=524288",
                  "-DCC_HOST_LOG=65536", "-DCC_HOST_FUNCTIONS=73",
                  "-DCC_HOST_NODES=1024", "-DCC_HOST_DEPTH=24",
                  "-DCC_HOST_OBJECTS=64", "-DCC_HOST_STORAGE=786432"]
        subprocess.run([*cc, *hosted, HERE / "cc.c",
                        HERE.parent / "experiments/ld/bootstrap_host.c", "-o", compiler],
                       check=True)
        translated = subprocess.run([compiler, "524288", "65536"],
                                    input=expression_fixture.SOURCE, capture_output=True,
                                    timeout=30, check=True)
        self.assertTrue(translated.stdout.startswith(b".role program\n.text\n"))
        self.assertIn(b"source=38550 assembly=278131 peak_nodes=824", translated.stderr)
        expression_object, _ = self.invoke("as", translated.stdout, 512 * 1024)

        runtime = (b"#pragma megados role program\n"
                   b"long stream_main(void);"
                   b"long read_byte(void){return -1;}"
                   b"long write_byte(long c){return 0;}"
                   b"long write_log_byte(long c){return 0;}"
                   b"long program_main(void){return stream_main();}")
        support, _ = self.invoke("bootstrap", runtime, 4096)
        support_object, _ = self.invoke("as", support, 4096)
        image, log = self.invoke("ld", counted(expression_object, support_object), 512 * 1024)
        self.assertEqual(log, b"linked\r\n")
        builder.seed.check_program(image, builder.seed.PORT.cpu, expression_fixture.HERE)

    def test_ir_reclaimed_for_each_function_and_bounded_within_one(self):
        expr = b" + ".join([b"1"]*10)
        unit = b"static int f%d(void) { return " + expr + b"; }\n"
        main = b"long program_main(void) { return f0(); }"
        self.invoke("bootstrap", b"".join(unit % i for i in range(10)) + main, 32768)
        source = b"long program_main(void) { return " + b"1+"*64 + b"1; }"
        output, log = self.invoke("bootstrap", source, 32768, 4096, 1)
        self.assertFalse(output)
        self.assertIn(b" - IR limit\r\n", log)

    def test_output_workspace_exhaustion_precedes_publication(self):
        unit = b"static int f%d(void) { return " + b"1+"*16 + b"1; }\n"
        main = b"long program_main(void) { return f0(); }"
        source = b"".join(unit % i for i in range(20)) + main
        text, log = self.invoke("bootstrap", source, 65536, 4096, 1)
        self.assertEqual(text, b"")
        self.assertIn(b" - assembly limit", log)

    def test_only_high_bit_is_true_and_call_conversions_narrow_twice(self):
        source = (HERE / "boundary.c").read_bytes()
        self.assertIn(b"ret i64 511255", self.clang_ir(source))
        asm, _ = self.invoke("bootstrap", source, 8192)
        self.image(asm)
        self.assertEqual(model.run(asm)[0], 511255)

    def test_lp64_pair_matrix(self):
        # Clang checks the expression type before return conversion as well
        # as the final signed long. Compile independent inputs in one batch.
        rows = list(pairs())
        reference = []
        for i, (_, source, kind, _) in enumerate(rows):
            unit = source.decode() + f"static_assert(_Generic(left()+right(), {kind}: 1, default: 0));\n"
            for name in ("left", "right", "program_main"):
                unit = unit.replace(name, name + str(i))
            reference.append(unit)
        ir = self.clang_ir("".join(reference).encode())
        answers = dict(re.findall(rb"define [^\n]*@program_main(\d+)\([^}]*?ret i64 (-?\d+)", ir))
        for i, (name, source, kind, expected) in enumerate(rows):
            with self.subTest(case=name):
                self.assertEqual(int(answers[str(i).encode()]), expected)
                asm, log = self.invoke("bootstrap", source, 8192)
                self.assertIn(f"program_main expression={kind} frame=".encode(), log)
                self.assertEqual(model.run(asm)[0], expected)

    def test_mixed_conditional_widens_before_two_nested_calls(self):
        source = (HERE / "witness.c").read_bytes()
        self.assertIn(b"ret i64 4294967297", self.clang_ir(source))
        assembly, log = self.invoke("bootstrap", source, 8192)
        self.image(assembly)
        self.assertEqual(model.run(assembly)[0], 4294967297)
        self.assertIn(b"call widen", assembly)
        self.assertIn(b"call bump", assembly)
        self.assertIn(b"source-call program_main widen", log)
        self.assertIn(b"source-call program_main bump", log)
        self.assertIn(b"helpers=0", log)
        self.assertIn(f"source={len(source)} assembly={len(assembly)} ".encode(), log)
        self.assertRegex(log, rb"peak_nodes=[1-9][0-9]*\r\ncompiled\r\n$")

    def test_external_call_objects_and_reference_values(self):
        for name, case in CALLS.items():
            with self.subTest(case=name):
                source = case.source()
                # Independently check C conversions in the same LP64 model.
                param = case.parameter + (" x" if case.value else "")
                check = f"x == ({case.rdi})" if case.value else "1"
                helper = (f"{case.result} reference({param}) {{ "
                          f"return {check} ? ({case.returned}) : 17; }}\n")
                ir = self.clang_ir(source + helper.encode())
                self.assertRegex(ir, f"ret i64 {case.answer()}\\b".encode())
                asm, log = self.invoke("bootstrap", source, 32768)
                self.assertEqual(asm.count(b".extern reference\n"), 1)
                self.assertEqual(log.count(b"source-call program_main reference\r\n"), 1)
                obj, _ = self.invoke("as", asm, 16384)
                inspect_call(obj)
                folder = self.work / name
                folder.mkdir()
                (folder / "unit.obj").write_bytes(obj)
                reference_image(folder, case.callee())

    def test_redeclarations_and_repeated_calls_share_one_import(self):
        source = (b"int unused(void); extern long f(unsigned int); long f(unsigned a);\n"
                  b"static long g(void) { return f(3); }\n"
                  b"extern long f(unsigned b); long program_main(void) { return f(g()); }")
        asm, log = self.invoke("bootstrap", source, 32768)
        self.assertEqual(asm.count(b".extern f\n"), 1)
        self.assertNotIn(b"unused", asm)
        self.assertIn(b"source-call g f\r\n", log)
        self.assertIn(b"source-call program_main f\r\n", log)
        self.assertEqual(log.count(b"external f byte="), 2)
        self.invoke("as", asm, 16384)

    def test_external_diagnostics(self):
        for label, source, at, why in refusals():
            with self.subTest(case=label):
                self.assertEqual(self.invoke("bootstrap", source, 32768, 4096, 1),
                                 (b"", f"byte {at} - {why}\r\n".encode()))
        for source, why in (
                (b"int f(char); int f(signed char);", "incompatible declaration"),
                (b"long f(int); static int f(int x){return x;}", "incompatible declaration"),
                (b"long f(int); static long f(int x){return x;}", "conflicting linkage"),
                (b"long f(void); long program_main(void){return f(1);}", "too many arguments"),
                (b"long f(int); long program_main(void){return f();}", "too few arguments"),
                (b"static long f(long x){return f(x);}", "unknown name")):
            with self.subTest(source=source):
                out, log = self.invoke("bootstrap", source, 32768, 4096, 1)
                self.assertFalse(out)
                self.assertRegex(log, rb"^byte \d+ - " + why.encode() + rb"\r\n$")

    def test_external_workspace_boundaries(self):
        for why, fit, refused in limits():
            with self.subTest(resource=why):
                asm, log = self.invoke("bootstrap", fit, 32768)
                self.assertIn(b".extern ", asm)
                if why == "workspace full":
                    self.assertEqual(len(fit) + len(asm), workspace.SPACE)
                if why == "assembly limit":
                    self.assertEqual(len(asm), 32768)
                if why == "IR limit":
                    self.assertIn(b"peak_nodes=127\r\n", log)
                out, message = self.invoke("bootstrap", refused, 65536, 4096, 1)
                self.assertFalse(out)
                self.assertRegex(message, rb"^byte \d+ - " + why.encode() + rb"\r\n$")
                if why == "IR limit":
                    self.assertEqual(message, b"byte %d - IR limit\r\n" % refused.rindex(b"f("))
                if why == "expression depth":
                    self.assertEqual(message, b"byte %d - expression depth\r\n" % refused.index(b"1"))
                self.assertEqual(self.invoke("bootstrap", fit, len(asm), len(log)), (asm, log))

    def test_ordinary_object_request_and_link(self):
        products = {}
        legacy = {}
        for unit, code in ((ordinary.CALLER, ordinary.CALL), (ordinary.HELPER, ordinary.helper(1)),
                           (ordinary.EDIT, ordinary.helper(2))):
            plain, _ = self.invoke("bootstrap", unit, 32768)
            obj, _ = self.invoke("as", plain, 4096)
            self.assertEqual(obj, ordinary.expected_object(code, b"MD0-SYSV-LP64-NR"))
            legacy[unit] = obj
            sources = [ordinary.REQUEST[:-1] + eol + unit for eol in (b"\n", b"\r\n", b"\r")]
            sources.append(workspace.late_call(ordinary.REQUEST, unit))
            for source in sources:
                text, log = self.invoke("bootstrap", source, 32768)
                self.assertEqual(text, PROGRAM + plain)
                self.assertIn(b"source=%d assembly=%d " % (len(source), len(text)), log)
                if unit == ordinary.CALLER:
                    self.assertIn(b"external helper byte=%d " % source.index(b"helper(40)"), log)
                obj, _ = self.invoke("as", text, 4096)
                self.assertEqual(obj, ordinary.expected_object(code, RECORD))
                products[unit] = obj

        # Isolated host exercise of the existing direct-input LD contract.
        caller = products[ordinary.CALLER]
        for change, unit in enumerate((ordinary.HELPER, ordinary.EDIT), 1):
            helper = products[unit]
            for order in ((caller, helper), (helper, caller)):
                image, log = self.invoke("ld", counted(*order), 1024)
                self.assertEqual((image, log), (ordinary.expected_image(change), b"linked\r\n"))
            for order, n in (((legacy[ordinary.CALLER], helper), 1), ((caller, legacy[unit]), 2)):
                self.assertEqual(self.invoke("ld", counted(*order), 1024, 512, 1),
                                 (b"", b"program ABI input %d\r\n" % n))

    def test_ordinary_request_is_exact_and_diagnostics_keep_physical_offsets(self):
        request, unit = ordinary.REQUEST, ordinary.HELPER
        plain = self.invoke("bootstrap", unit, 32768)[0]
        self.assertEqual(self.invoke("bootstrap", b"// " + request + unit, 32768)[0], plain)
        for invalid in (request.replace(b"program", b"kernel") + unit,
                        request[:-1] + b"mer\n" + unit, request[:-1] + b",driver\n" + unit,
                        request[:-1] + b" " + unit, request.replace(b"role", b"roles") + unit):
            at = next((i for i, (a, b) in enumerate(zip(request, invalid)) if a != b), len(invalid))
            self.assertEqual(self.invoke("bootstrap", invalid, 32768, 4096, 1),
                             (b"", b"byte %d - expected #pragma megados role program\r\n" % at))
        for prefix in (b" ", request, unit):
            self.assertEqual(self.invoke("bootstrap", prefix + request + unit, 32768, 4096, 1),
                             (b"", b"byte %d - expected type\r\n" % len(prefix)))
        for _, body, at, why in refusals():
            self.assertEqual(self.invoke("bootstrap", request + body, 32768, 4096, 1),
                             (b"", f"byte {len(request)+at} - {why}\r\n".encode()))

    def test_ordinary_request_needs_a_complete_input_before_output(self):
        request = ordinary.REQUEST
        for end in range(len(b"#pragma"), len(request)):
            self.assertEqual(self.invoke("bootstrap", request[:end], 32768, 4096, 1),
                             (b"", b"byte %d - expected #pragma megados role program\r\n" % end))
        self.assertEqual(self.invoke("bootstrap", request, 32768, 4096, 1),
                         (b"", b"byte %d - missing entry\r\n" % len(request)))
        source = request + ordinary.CALLER
        for end in (0, len(request), len(source)):
            self.assertEqual(self.invoke("bootstrap", source, 32768, 4096, 1, end),
                             (b"", b"byte %d - read failed\r\n" % end))

    def test_ordinary_source_and_assembly_limits_and_retry(self):
        # Charge the source request and its emitted directive independently.
        dense = next(fit for why, fit, _ in limits() if why == "assembly limit")
        shared = (ordinary.REQUEST + ordinary.CALLER).ljust(workspace.SPACE - 264)
        large = ordinary.REQUEST + dense.replace(b"11+", b"1+", len(PROGRAM))
        for unit, why in ((shared, "workspace full"), (large, "assembly limit")):
            text, log = self.invoke("bootstrap", unit, 32768)
            self.assertTrue(text.startswith(PROGRAM))
            if why == "assembly limit":
                self.assertEqual(len(text), 32768)
                over = unit.replace(b"1+", b"11+", 1)
            else:
                self.assertEqual(len(unit) + len(text), workspace.SPACE)
                over = unit + b" "
            self.assertEqual(self.invoke("bootstrap", over, 32768, 4096, 1),
                             (b"", f"byte {len(over)} - {why}\r\n".encode()))
            self.assertEqual(self.invoke("bootstrap", unit, len(text)-1, 4096, 1),
                             (text[:-1], b"byte %d - output full\r\n" % len(unit)))
            self.assertEqual(self.invoke("bootstrap", unit, len(text), len(log)-1, 2),
                             (text, log[:-1]))
            self.assertEqual(self.invoke("bootstrap", unit, len(text), len(log)), (text, log))

    def test_exported_layout_helper_and_refused_replacement(self):
        source = charmap.HELPER.read_bytes()
        text, log = self.invoke("bootstrap", source, 32768)
        self.assertTrue(text.startswith(b".text\n.globl glyph_column\nglyph_column:\n"))
        self.assertIn(b"expression=unsigned frame=32 result=INTEGER argument=INTEGER", log)
        obj, _ = self.invoke("as", text, 16384)
        charmap.check_helper(obj)
        folder = self.work / "charmap"
        folder.mkdir()
        (folder / "unit.obj").write_bytes(obj)
        reference_image(folder, charmap.ENTRY)
        for at in (100, 107, 124, obj.index(b"MD0-"), len(obj)-21, len(obj)-2):
            broken = bytearray(obj)
            broken[at] ^= 1
            with self.assertRaises(ValueError):
                charmap.check_helper(broken)
        for name, invalid, offset, why in charmap.refusals():
            with self.subTest(case=name):
                self.assertEqual(self.invoke("bootstrap", invalid, 32768, 4096, 1),
                                 (b"", f"byte {offset} - {why}\r\n".encode()))
        self.assertEqual(self.invoke("bootstrap", source, len(text)-1, 4096, 1),
                         (text[:-1], f"byte {len(source)} - output full\r\n".encode()))
        self.assertEqual(self.invoke("bootstrap", source, len(text), len(log)), (text, log))
        self.assertEqual((folder / "unit.obj").read_bytes(), obj)

    def test_export_reuses_declared_slot_and_preserves_later_signatures(self):
        unit = (b"long scale(int); int next_value(unsigned); long scale(int v){return v*3;}"
                b"static int local(void){return next_value(7);}"
                b"extern long total(void){return scale(local());}")
        text, log = self.invoke("bootstrap", unit, 32768)
        self.assertEqual(re.findall(rb"(?m)^\.globl (\w+)$", text), [b"scale", b"total"])
        self.assertEqual(re.findall(rb"(?m)^\.extern (\w+)$", text), [b"next_value"])
        self.assertIn(b"source-call total scale\r\n", log)
        self.assertNotIn(b"external scale", log)
        self.assertNotIn(b"program_main", text)
        self.invoke("as", text, 16384)
        # A compatible definition consumes no extra signature at the limit.
        decls = b"".join(b"int fn%d(void);" % i for i in range(31))
        fit = decls + b"int fn0(void){return fn30();}"
        text, _ = self.invoke("bootstrap", fit, 32768)
        self.assertIn(b".extern fn30\n", text)
        self.assertEqual(self.invoke("bootstrap", fit+b"int new_name(void);", 32768, 4096, 1),
                         (b"", f"byte {len(fit)+4} - function limit\r\n".encode()))

    def test_exported_bool_receives_only_the_low_argument_byte(self):
        # The caller supplies a valid DIL but leaves unrelated bits set.
        asm, _ = self.invoke("bootstrap", b"bool echo(bool v){return v;}", 32768)
        for bits, expected in ((256, 0), (257, 1)):
            caller = (b"program_main:\n pushq %%rbp\n movq %%rsp, %%rbp\n"
                      b" movq $%d, %%rdi\n call echo\n leave\n retq\n" % bits)
            self.assertEqual(model.run(asm + caller)[0], expected)

    def test_export_still_checks_entry_linkage_and_parameters(self):
        for unit, why in (
                (b"int f(void);", "missing entry"),
                (b"static long f(void){return 1;}", "missing entry"),
                (b"int f(void){return 2;} int program_main(void){return 1;}", "invalid entry"),
                (b"int f(void){return 2;} static long program_main(void){return 1;}", "invalid entry"),
                (b"int f(int){return 0;}", "missing parameter name"),
                (b"long f(void){return f();}", "unknown name"),
                (b"int f(unsigned); int f(int x){return x;}", "incompatible declaration"),
                (b"int f(int); static int f(int x){return x;}", "conflicting linkage")):
            with self.subTest(unit=unit):
                out, msg = self.invoke("bootstrap", unit, 32768, 4096, 1)
                self.assertFalse(out)
                self.assertRegex(msg, rb"^byte \d+ - " + why.encode() + rb"\r\n$")

    def test_external_object_check_rejects_wrong_reference_and_marker(self):
        asm, _ = self.invoke("bootstrap", CALLS["i8"].source(), 32768)
        obj, _ = self.invoke("as", asm, 16384)
        offset = inspect_call(obj)
        marker = obj.index(b"MD0-SYSV-LP64-NR")
        for index in (100+offset, marker, marker+16, marker+20, marker+24, marker+26+18+12):
            with self.subTest(index=index):
                damaged = bytearray(obj)
                damaged[index] ^= 1
                with self.assertRaises(ValueError):
                    inspect_call(damaged)


if __name__ == "__main__":
    unittest.main()
