"""compiler/header_host.py | Check the native include path against a separate C run.

See README.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
import subprocess

from bootstrap_test import builder
import enums
import headers as h
import model
import ordinary
import records
import storage
from workspace import SPACE


class HeaderChecks:
    def test_hexadecimal_type_and_boundaries(self):
        for expr, expected in ((b"0xffffffff + 1", 0), (b"0X80000000", 2147483648),
                               (b"0x00000000DeadBEefU", 3735928559), (b"0xFe - 1", 253),
                               (b"0x7fffffff < -1", 0), (b"-0x1u", 4294967295)):
            src = b"long program_main(void){return " + expr + b";}"
            asm, _ = self.invoke("bootstrap", src, 32768)
            self.assertEqual(model.run(asm)[0], expected)
            self.assertIn(b"ret i64 %d" % expected, self.clang_ir(src))
        for token, reason in ((b"0X", b"expected hex digit"), (b"0x10z", b"invalid integer suffix"),
                              (b"0xE+1", b"invalid integer suffix"), (b"0x1uu", b"invalid integer suffix"),
                              (b"0x100000000", b"literal overflow"), (b"010", b"octal literal unsupported")):
            code = b"long f(void){return " + token + b";}"
            stream = h.bundle(h.INCLUDE + h.SIMPLE, [(b"a", code)])
            self.assertEqual(self.invoke("bootstrap", stream, 32768, 4096, 1),
                             (b"", h.diagnostic(code.index(token), reason, b"a")))

    def test_void_calls_and_unsigned_pairs(self):
        decl = (b"struct P{unsigned x,y;};void mark(void);void step(int);"
                b"void put(struct P,int,struct P);long see(struct P);")
        pair = b"(struct P){0XFFFFFFFFu,2147483648,}"
        code = (decl + b"long main_loop(long n){long k=n;mark();while(k){step(k);mark();k=k-1;}"
                b"put(" + pair + b", 2, (struct P){3,4});return see(" + pair + b");}")
        asm, log = self.invoke("bootstrap", code, 32768)
        self.assertEqual(asm.count(b".extern mark\n"), 1)
        self.assertEqual(asm.count(b" call mark\n"), 2)
        self.assertIn(b"argument=record,int,record result=void", log)
        self.assertIn(b"movq $-1, %rax\n movl %eax, %eax", asm)
        self.assertIn(b"movq $-2147483648, %rax\n movl %eax, %eax", asm)
        self.invoke("as", asm, 16384)
        # Maximal parse depth still admits the two-word literal.
        deep = decl + b"long f(void){return " + b"("*23 + b"see(" + pair + b")" + b")"*23 + b";}"
        self.invoke("bootstrap", deep, 32768)
        for tail, mark, reason in (
                (b"return mark();", b"mark", b"unsupported void call"),
                (b"step(mark());return 0;", b"mark", b"unsupported void call"),
                (b"if(mark())return 1;return 0;", b"mark", b"unsupported void call"),
                (b"long v=mark();return v;", b"mark", b"unsupported void call"),
                (b"mark()+1;return 0;", b"+", b"unexpected token"),
                (b"step();return 0;", b")", b"too few arguments"),
                (b"mark(1);return 0;", b"1", b"too many arguments"),
                (b"send(1,2,3,4," + pair + b");return 0;", b"(struct P)", b"unsupported fifth argument"),
                (b"bad(0);return 0;", b"bad", b"unsupported record argument")):
            pre = (decl + b"void send(int,int,int,int,struct P);struct Q{unsigned a;int b;};"
                   b"void bad(struct Q);long f(void){")
            self.assertEqual(self.invoke("bootstrap", pre + tail + b"}", 32768, 4096, 1),
                             (b"", h.diagnostic(len(pre) + tail.index(mark), reason)))
        self.assertEqual(self.invoke("bootstrap", code, len(asm), len(log)), (asm, log))

    def test_storage_capacity_conflicts_and_retry(self):
        main = h.INCLUDE + b"long program_main(void){return !&a15;}"
        good = h.bundle(main, [(b"a", storage.TAGS + storage.objects(16))])
        self.check_header_retry(good, storage.refusals())
        asm, _ = self.invoke("bootstrap", good, 32768)
        self.assertEqual(asm.count(b".zero 8\n"), 16)
        t = b"struct X {char b;};static struct X x[786432];"
        code = t + b"long program_main(void){return !x;}"
        asm, _ = self.invoke("bootstrap", code, 32768)
        self.assertIn(b".zero 786432\n", asm)
        self.image(asm)
        for src in (t.replace(b"786432", b"786433"), t + b"static struct X y;"):
            at = src.rindex(b"y;") if b"y;" in src else src.index(b"x[")
            self.assertEqual(self.invoke("bootstrap", src + h.SIMPLE, 32768, 4096, 1),
                             (b"", h.diagnostic(at, b"storage limit")))

    def test_storage_declarations_and_aliases(self):
        # One tentative declaration and one definition own the same
        # storage. The last array element and the object are distinct.
        src = (storage.TAGS + b"static struct A a[3];static struct A a[3]={0};"
               b"static struct A b={};static struct A b;"
               b"static long save(struct A *p,struct A *q){p->x=55;q->x=-1;return 0;}"
               b"static long read(const struct A *p){return p->x;}"
               b"long program_main(void){if(save(&a[2],&b)) return -1;"
               b"return read(a)+read(&a[2])+read(&b);}")
        asm, _ = self.invoke("bootstrap", src, 32768)
        self.assertEqual(asm.count(b".zero "), 2)
        self.assertIn(b".zero 24\n", asm)
        self.assertIn(b".zero 8\n", asm)
        self.image(asm)
        self.assertIn(b"ret i64 54", self.clang_ir(src))

    def test_storage_namespace_fields_and_locations(self):
        prefix = storage.TAGS + b"static struct A here;"
        stream = h.bundle(h.INCLUDE + b"long program_main(void){return !&here;}", [(b"a", prefix)])
        bad = []
        for tail, mark, why in (
                (b"long here(void);", b"here", b"object name conflict"),
                (b"typedef long here;", b"here", b"typedef name conflict"),
                (b"enum E {here};", b"here", b"enumerator conflict"),
                (b"typedef int T;static struct A T;", b"T;", b"typedef name conflict"),
                (b"enum E {T};static struct A T;", b"T;", b"object name conflict"),
                (b"static struct X x;", b"X", b"unknown tag"),
                (b"enum E {T};static struct E x;", b"E x", b"wrong tag kind"),
                (b"static struct A x[-1];", b"-", b"expected array extent"),
                (b"static struct A x[4294967296];", b"4294", b"literal overflow"),
                (b"static struct A x[98304];", b"x[", b"storage limit"),
                (b"long f(void){return here;}", b"here", b"expected record address"),
                (b"long f(long here){return !&here;}", b"here", b"expected static object"),
                (b"static struct A v[1];long f(void){return !&v;}",
                 b"&", b"unsupported array address"),
                (b"long f(const struct A *p){p->x=1;return 0;}", b"x=", b"const field"),
                (b"struct C{const int k;};long f(struct C *p){p->k=2;return 0;}",
                 b"k=", b"const field"),
                (b"struct C{char k;};long f(struct C *p){return p->k;}",
                 b"k;", b"unsupported field type"),
                (b"long f(struct A *p){return p->y;}", b"y", b"unknown field"),
                (b"long f(long p){return p->x;}", b"->", b"expected record pointer"),
                (b"long f(char *p){return p->x;}", b"->", b"expected record pointer"),
                (b"long f(struct A *p){return p- >x;}", b">", b"expected identifier"),
                (b"long f(struct A *p){p->x=p;return 1;}", b"p;", b"pointer used as integer")):
            code = prefix + b"\r\n" + tail
            bad.append((tail, h.bundle(h.INCLUDE + h.SIMPLE, [(b"a", code)]),
                        h.diagnostic(code.rindex(mark), why, b"a")))
        self.check_header_retry(stream, bad)

    def test_storage_alignment_and_deep_addresses(self):
        prefix = b"struct C {char c;};struct L {long x;};"
        data = (prefix + b"static struct C pad[786417];static struct L last;"
                b"long program_main(void){return !&last;}")
        asm, _ = self.invoke("bootstrap", data, 32768)
        self.assertIn(b".zero 7\n.B1:\n .zero 8\n", asm)
        self.image(asm)
        over = data.replace(b"786417", b"786425")
        self.assertEqual(self.invoke("bootstrap", over, 32768, 4096, 1),
                         (b"", h.diagnostic(over.index(b"last"), b"storage limit")))
        for query in (b"&v[1]", b"v", b"p->x"):
            data = (prefix + b"static struct L v[2];long g(struct L *p){if(" + b"("*23 +
                    query + b")"*23 + b")return 1;return 0;}")
            asm, _ = self.invoke("bootstrap", data, 32768)
            self.invoke("as", asm, 16384)
        # A legal layout can exceed a signed displacement even when
        # no instance is allocated in this translation.
        chain = b"struct T0 {long a,b,c,d;};" + b"".join(
            b"struct T%d {struct T%d a,b,c,d;};" % (n, n-1) for n in range(1, 14))
        code = (chain + b"struct H {struct T13 first;int x;};"
                b"long f(struct H *p){return p->x;}")
        self.assertEqual(self.invoke("bootstrap", code, 32768, 4096, 1),
                         (b"", h.diagnostic(code.rindex(b"x"), b"field offset limit")))

    def test_enum_values_layout_and_scope(self):
        source = (b"enum A { A, middle, last, }; enum B { zero, one };"
                  b"struct C {char a; enum A A, next; char b;};"
                  b"long program_main(void){long middle=7;return "
                  b"sizeof(enum A)*100000+alignof(enum B)*10000+sizeof(struct C)*1000+"
                  b"__builtin_offsetof(struct C,next)*100+(A+last+one+zero)*10+middle;}")
        asm, _ = self.invoke("bootstrap", source, 32768)
        self.assertEqual(model.run(asm)[0], 456837)
        self.assertIn(b"ret i64 456837", self.clang_ir(source))
        # Enumeration constants are int. A value with enum type has
        # the target's unsigned int representation, even on return.
        code = (b"enum E { A, B }; enum E f(enum E);"
                b"enum E f(enum E B){if(B) return B;return -1;}"
                b"long program_main(void){return (A-1<0)+f(A)+f(9);}")
        wide = code.replace(b"return (A-1<0)", b"long n=A-1<0;return n")
        for data, expected in ((code, 9), (wide, 4294967305)):
            asm, _ = self.invoke("bootstrap", data, 32768)
            self.assertEqual(model.run(asm)[0], expected)
            self.assertIn(b"ret i64 %d" % expected, self.clang_ir(data))

    def test_enum_refusals_and_retry(self):
        full = enums.sequence(64)
        main = h.INCLUDE + b"long program_main(void){return v63+v0;}"
        stream = h.bundle(main, [(b"a", full)])
        self.assertEqual(model.run(self.invoke("bootstrap", stream, 32768)[0])[0], 63)
        tags = b"".join(b"enum E%d { x%d };" % (i, i) for i in range(16))
        prefix = b"enum E {A}; enum F {B};"
        bad = []
        for data, mark, why in (
                (enums.sequence(65), b"v64", b"enumerator limit"),
                (tags + b"enum Last {z};", b"Last", b"tag limit"),
                (b"enum {x};", b"{", b"expected identifier"),
                (b"enum E {};", b"}", b"expected identifier"),
                (b"enum E {x,,y};", b",y", b"expected identifier"),
                (b"enum E {x y};", b"y", b"unexpected token"),
                (b"enum E {x=3};", b"=", b"unexpected token"),
                (b"enum E {return};", b"return", b"expected identifier"),
                (b"enum E {x,x};", b"x", b"enumerator conflict"),
                (b"enum E {x};enum F {x};", b"x", b"enumerator conflict"),
                (b"typedef int x;enum E {x};", b"x", b"enumerator conflict"),
                (b"int x(void);enum E {x};", b"x", b"enumerator conflict"),
                (b"enum E {x};typedef int x;", b"x", b"typedef name conflict"),
                (b"enum E {x};int x(void);", b"x", b"enumerator conflict"),
                (b"struct E {int x;};enum E {y};", b"E", b"duplicate tag"),
                (prefix + b"enum E {x};", b"E", b"duplicate tag"),
                (prefix + b"struct C {struct E x;};", b"E", b"wrong tag kind"),
                (prefix + b"int f(struct E *);", b"E", b"wrong tag kind"),
                (b"struct S {int x;};enum S f(void);", b"S f", b"wrong tag kind"),
                (b"struct S {enum S x;};", b"S x", b"wrong tag kind"),
                (prefix + b"int f(enum E *);", b"*", b"unexpected token"),
                (prefix + b"int f(enum E);int f(unsigned);", b"f(", b"incompatible declaration"),
                (prefix + b"static enum X { C };", b"X", b"unknown tag"),
                (prefix + b"enum X g(void);", b"X", b"unknown tag"),
                (prefix + b"int g(enum E);int g(enum F);", b"g(", b"incompatible declaration"),
                (prefix + b"enum E g(void);enum F g(void);", b"g(", b"incompatible declaration"),
                (prefix + b"long g(void){return sizeof(struct E);}", b"E", b"wrong tag kind"),
                (prefix + b"long g(void){return __builtin_offsetof(enum E,A);}",
                 b"enum", b"expected keyword")):
            bad.append((data, h.bundle(main, [(b"a", data)]),
                        h.diagnostic(data.rindex(mark), why, b"a")))
        self.check_header_retry(stream, bad)

    def test_enum_last_tag_and_deep_lookup(self):
        tags = b"".join(b"struct t%d {int n;};" % i for i in range(15))
        source = b" " * 32768 + tags + enums.sequence(64) + b"long program_main(void){return "
        for query, result in ((b"v63", 63), (b"sizeof(enum Count)", 4)):
            data = source + b"("*23 + query + b")"*23 + b";}"
            self.assertEqual(model.run(self.invoke("bootstrap", data, 32768)[0])[0], result)

    def test_enum_external_and_char_pointer(self):
        prefix = b"enum E {A};enum E read(const char *,enum E);"
        body = b"long send(char *p){return read(p,A);}"
        asm, log = self.invoke("bootstrap", prefix + body, 32768)
        self.assertIn(b"argument=const char *,enum result=enum", log)
        self.assertIn(b" call read\n movl %eax, %eax\n", asm)
        self.invoke("as", asm, 16384)
        for head, tail in ((prefix.replace(b"const ", b""), body.replace(b"char", b"const char")),
                           (b"struct T {int x;};" + prefix, body.replace(b"char", b"struct T")),
                           (prefix, body.replace(b"p,A", b"p,p"))):
            code = head + tail
            why = b"pointer used as integer" if b"p,p" in tail else b"incompatible pointer"
            self.assertEqual(self.invoke("bootstrap", code, 32768, 4096, 1),
                             (b"", h.diagnostic(code.rindex(b"p"), why)))

    def test_parameter_record_identity_and_qualification(self):
        tags = b"struct A {int x;};struct B {int x;};"
        proto = b"long read(const struct A *, int, struct B *);"
        named = b"long read(struct A const *x, int y, struct B *z);"
        good = b"long send(struct A *p, struct B *q){return read(p, 3, q);}"
        asm, log = self.invoke("bootstrap", tags + proto + named + good, 32768)
        self.assertEqual(asm.count(b".extern read\n"), 1)
        self.assertIn(b"argument=const record *,int,record * result=long", log)
        self.invoke("as", asm, 16384)
        for tail, why in (
                (named.replace(b"B *", b"A *"), "incompatible declaration"),
                (named.replace(b"const ", b""), "incompatible declaration"),
                (good.replace(b"p, 3, q", b"q, 3, p"), "incompatible pointer"),
                (good.replace(b"struct B *", b"const struct B *"), "incompatible pointer"),
                (b"long f(struct Missing *x);", "unknown tag"),
                (b"long f(struct A *x, int x);", "duplicate parameter"),
                (b"long f(struct A *, int y){return y;}", "missing parameter name"),
                (b"long f(struct A a){return 1;}", "unsupported record parameter"),
                (b"long f(struct A **p);", "unexpected token")):
            with self.subTest(tail=tail):
                output, message = self.invoke("bootstrap", tags + proto + tail + h.SIMPLE, 32768, 4096, 1)
                self.assertEqual(output, b"")
                self.assertRegex(message, rb"^byte \d+ - " + why.encode() + rb"\r\n$")

    def test_parameter_refuse_pointer_as_integer(self):
        head = b"struct A{int x;};long as_int(long);long use(struct A *p){return "
        for expr in (b"p", b"as_int(p)", b"p+1", b"p-p", b"-p", b"p<2", b"1?p:p", b"p*2"):
            with self.subTest(expr=expr):
                output, message = self.invoke("bootstrap", head + expr + b";}", 32768, 4096, 1)
                self.assertFalse(output)
                self.assertIn(b"pointer", message)

    def test_parameter_limit_and_same_process_retry(self):
        tags = b"struct A{long x;};"
        head = b"static long combine(struct A *p, long n, long m, long k, long l)"
        good = head + b"{return p?0:n+m+k+l;}long program_main(void){return combine(0,1,2,3,4);}"
        stream = h.bundle(h.INCLUDE + good, [(b"a", tags)])
        bad = head[:-1] + b",int tail);"
        self.check_header_retry(stream, [("six", h.bundle(h.INCLUDE + good, [(b"a", tags + bad)]),
                                          h.diagnostic(len(tags) + bad.index(b"int tail"),
                                                       b"parameter limit", b"a"))])

    def test_parameter_fifth_register_and_last_tag(self):
        tags = b"".join(b"struct t%d {int n;};" % i for i in range(16))
        code = (tags + b"long use(struct t15 *, int, int, int, unsigned long);"
                b"long use(struct t15 *p, int x, int y, int z, unsigned long n){"
                b"unsigned char a[3];return p?0:n;}"
                b"long program_main(void){return use(0,1,2,3,2147483647);}")
        asm, log = self.invoke("bootstrap", code, 32768)
        self.assertIn(b" movq $2147483647, %r8\n", asm)
        self.assertNotIn(b".extern", asm)
        self.image(asm)
        for old, new, why in (
                (b"t15 *p", b"t14 *p", b"incompatible declaration"),
                (b"a[3]", b"a[4]", b"local limit"),
                (b"2147483647", b"2147483648", b"unsupported fifth argument")):
            with self.subTest(new=new):
                out, error = self.invoke("bootstrap", code.replace(old, new), 32768, 4096, 1)
                self.assertFalse(out)
                self.assertTrue(error.endswith(b" - " + why + b"\r\n"), error)
        self.assertEqual(self.invoke("bootstrap", code, len(asm), len(log)), (asm, log))

    def test_record_layout_matches_lp64(self):
        # Deliberately share a tag, field and typedef spelling. The two
        # fields in "const char *text, flag" have different alignments.
        declarations = (b"typedef unsigned short pair;"
                        b"struct pair {char c; pair pair;};"
                        b"struct note {const char *text, flag; struct pair pair; "
                        b"bool visible; const struct note *next; long value; char tail;};")
        for query, answer in (
                (b"sizeof(struct pair)", 4), (b"alignof(struct pair)", 2),
                (b"__builtin_offsetof(struct pair, pair)", 2),
                (b"sizeof(struct note)", 40), (b"alignof(struct note)", 8),
                (b"__builtin_offsetof(struct note, text)", 0),
                (b"__builtin_offsetof(struct note, flag)", 8),
                (b"__builtin_offsetof(struct note, pair)", 10),
                (b"__builtin_offsetof(struct note, visible)", 14),
                (b"__builtin_offsetof(struct note, next)", 16),
                (b"__builtin_offsetof(struct note, value)", 24),
                (b"__builtin_offsetof(struct note, tail)", 32)):
            with self.subTest(query=query):
                source = declarations + b"long program_main(void){return " + query + b";}"
                asm, log = self.invoke("bootstrap", source, 32768)
                self.assertIn(b"expression=unsigned long ", log)
                self.assertEqual(model.run(asm)[0], answer)
                self.assertIn(b"ret i64 %d\n" % answer, self.clang_ir(source))
        subprocess.run([self.work / "check-ir", "--records", declarations], check=True)

    def test_record_limits_and_recovery(self):
        # One tag and four members per level. At level 13 even a short
        # declaration represents 2 GiB. Check widening past INT_MAX.
        chain = b"struct s0 {long a,b,c,d;};" + b"".join(
            b"struct s%d {struct s%d a,b,c,d;};" % (n, n-1) for n in range(1, 14))
        big = chain + b"long program_main(void){return sizeof(struct s13);}"
        self.assertEqual(model.run(self.invoke("bootstrap", big, 32768)[0])[0], 1 << 31)
        full = b"".join(b"struct s%d {int a,b,c,d;};" % i for i in range(16))
        end = b"long program_main(void){return __builtin_offsetof(struct s15,d);}"
        good = h.bundle(h.INCLUDE + end, [(b"a", full)])
        self.assertEqual(model.run(self.invoke("bootstrap", good, 32768)[0])[0], 12)
        bad = list(records.refusals())
        for name, data, mark, why in (
                ("tags", full + b"struct extra {int a;};", b"extra", b"tag limit"),
                ("fields", full[:-2] + b"int extra;};", b"extra", b"field limit"),
                ("size", chain + b"struct huge {struct s13 a,extra;};", b"extra", b"record size limit")):
            bad.append((name, data, h.diagnostic(data.index(mark), why)))
        self.check_header_retry(good, bad)

    def test_record_query_at_maximum_depth(self):
        prefix = b"struct A {char x; int y;}; long program_main(void){return "
        query = b"__builtin_offsetof(struct A,y)"
        for n in (23, 24):
            source = prefix + b"("*n + query + b")"*n + b";}"
            if n == 23:
                self.assertEqual(model.run(self.invoke("bootstrap", source, 32768)[0])[0], 4)
            else:
                self.assertEqual(self.invoke("bootstrap", source, 32768, 4096, 1),
                                 (b"", h.diagnostic(source.index(query), b"nesting limit")))

    def test_headers_continued_comment_reference(self):
        # Clang and CC receive the same original files. Only Clang can
        # join the physical lines, so CC must reject the first input.
        root = self.work / "splice"
        root.mkdir()
        for key, data in h.RESULT:
            (root / key.decode()).write_bytes(data)
        for main in (h.CONTINUED, h.CORRECTED):
            ir = subprocess.check_output([builder.seed.PORT.cpu.compiler()[0], "-std=c23",
                                          "-target", "x86_64-unknown-none-elf", "-ffreestanding",
                                          "-nostdinc", "-I", root, "-O2", "-S", "-emit-llvm",
                                          "-x", "c", "-", "-o", "-"], input=main)
            self.assertIn(b"ret i64 7", ir)
        self.assertEqual(self.invoke("bootstrap", h.bundle(h.CONTINUED, h.RESULT), 32768, 4096, 1),
                         (b"", h.diagnostic(22, b"unsupported line splice")))
        good = h.bundle(h.CORRECTED, h.RESULT)
        asm, _ = self.invoke("bootstrap", good, 32768)
        self.assertEqual(model.run(asm)[0], 7)
        # The check is file-local. A final backslash without a newline
        # in a comment and a splice in an unused header have no effect.
        safe = h.bundle(h.CORRECTED + b"// end\\", h.RESULT + [(b"x", b"\\\n")])
        self.assertEqual(self.invoke("bootstrap", safe, 32768)[0], asm)

    def test_headers_original_files_and_narrowing(self):
        stream = h.bundle(h.MAIN, h.INPUTS)
        asm, log = self.invoke("bootstrap", stream, 32768)
        self.assertIn(b"source=%d assembly=%d " % (len(stream), len(asm)), log)
        self.assertEqual(model.run(asm)[0], h.ANSWER)
        self.assertEqual(self.invoke("bootstrap", h.bundle(h.MAIN, reversed(h.INPUTS)), 32768),
                         (asm, log))
        # Give Clang physical files only as an independent reference.
        root = self.work / "include"
        (root / "grid").mkdir(parents=True)
        for name, source in h.INPUTS:
            (root / name.decode()).write_bytes(source)
        ir = subprocess.check_output([builder.seed.PORT.cpu.compiler()[0], "-std=c23",
                                      "-target", "x86_64-unknown-none-elf", "-ffreestanding",
                                      "-nostdinc", "-I", root, "-O2", "-S", "-emit-llvm",
                                      "-Wno-constant-conversion", "-x", "c", "-", "-o", "-"],
                                     input=h.MAIN)
        self.assertIn(b"ret i64 %d" % h.ANSWER, ir)
        changed = h.ROW.replace(b"80", b"81")
        other = h.bundle(h.MAIN, [h.INPUTS[0], (b"grid/row.h", changed)])
        self.assertEqual(model.run(self.invoke("bootstrap", other, 32768)[0])[0], 169)

    def test_headers_ordinary_signature_and_resumption(self):
        stream = h.ordinary_caller()
        asm, log = self.invoke("bootstrap", stream, 32768)
        self.assertIn(b"external helper byte=%d argument=long result=long" % stream.index(b"helper(40)"), log)
        self.assertEqual(asm, self.invoke("bootstrap", ordinary.REQUEST + ordinary.CALLER, 32768)[0])
        self.assertIn(b".role program\n", asm)
        self.invoke("as", asm, 4096)

    def test_headers_failure_and_retry_in_one_process(self):
        self.check_header_retry(h.bundle(h.MAIN, h.INPUTS), h.refusals())

    def test_headers_splice_and_eof_retry_in_one_process(self):
        self.check_header_retry(h.bundle(h.CORRECTED, h.RESULT), h.splice_refusals())

    def check_header_retry(self, stream, refusals):
        asm, log = self.invoke("bootstrap", stream, 32768)
        image = self.image(asm)
        args = [self.work / "check-ir", "32768,4096", stream]
        messages = log + b"exit 0\n"
        for name, bad, expected in refusals:
            with self.subTest(name=name):
                self.assertEqual(self.invoke("bootstrap", bad, 32768, 4096, 1), (b"", expected))
                args.extend(["32768,4096", bad])
                messages += expected + b"exit 1\n"
        args.extend([f"{len(asm)-1},4096", stream, f"{len(asm)},{len(log)}", stream])
        messages += h.diagnostic(len(stream), b"output full") + b"exit 1\n"
        seen = subprocess.run(args, capture_output=True, timeout=10, check=True)
        self.assertEqual(seen.stderr, messages + log + b"exit 0\n")
        self.assertEqual(seen.stdout, asm + asm[:-1] + asm)
        self.assertEqual(self.image(seen.stdout[-len(asm):]), image)
        for stop in (stream.index(b"\x1e"), len(stream)-1, len(stream)):
            self.assertEqual(self.invoke("bootstrap", stream, 32768, 4096, 1, stop),
                             (b"", h.diagnostic(stop, b"read failed")))

    def test_headers_entry_prototype_shares_the_ordinary_namespace(self):
        entries = [(b"a", b"long program_main(void);")]
        good = h.bundle(h.INCLUDE + h.SIMPLE, entries)
        self.assertEqual(self.invoke("bootstrap", good, 32768)[0],
                         self.invoke("bootstrap", h.SIMPLE, 32768)[0])
        bad = h.INCLUDE + b"typedef int program_main; long f(void){return 1;}"
        self.assertEqual(self.invoke("bootstrap", h.bundle(bad, entries), 32768, 4096, 1),
                         (b"", h.diagnostic(bad.index(b"program_main"), b"typedef name conflict")))

    def test_headers_limits_and_collisions(self):
        keys = [(bytes([n]), b"") for n in range(97, 105)]
        deep = [(key, b"#include <" + bytes([key[0]+1]) + b">") for key, _ in keys[:-1]]
        full = h.bundle(h.INCLUDE*4 + h.SIMPLE, deep + keys[-1:])
        asm = self.invoke("bootstrap", full, 32768)[0]
        self.assertEqual(model.run(asm)[0], 17)
        fit = b" "*(SPACE-len(asm)-len(full)) + full
        self.assertEqual(self.invoke("bootstrap", fit, 32768)[0], asm)
        self.assertEqual(self.invoke("bootstrap", b" " + fit, 32768, 4096, 1),
                         (b"", h.diagnostic(len(fit)+1, b"workspace full")))
        key = b"z"*63
        aliases = b"".join(b"typedef int a%d;" % i for i in range(16))
        source = b"#include <" + key + b">\n" + h.SIMPLE
        self.invoke("bootstrap", h.bundle(source, [(key, aliases + b"typedef a1 a2;")]), 32768)
        for stream, at, why, path in (
                (h.bundle(source, [(key, aliases + b"typedef int t;")]), len(aliases)+12, b"typedef limit", key),
                (h.bundle(source, [(key+b"z", b"")]), len(source)+66, b"header name limit", b""),
                (h.bundle(h.SIMPLE, keys[:1]*2), len(h.SIMPLE)+6, b"duplicate header", b""),
                (h.bundle(h.SIMPLE, [(b"../x", b"")]), len(h.SIMPLE)+3, b"invalid header name", b""),
                (h.bundle(b"#include <a>!\n", keys), 12, b"extra directive text", b""),
                (h.bundle(h.SIMPLE + h.INCLUDE, keys), len(h.SIMPLE), b"misplaced directive", b""),
                (h.bundle(h.INCLUDE + h.SIMPLE, [(b"a", b"typedef int t")]), 13, b"unexpected token", b"a"),
                (b"typedef int t;typedef long t;", 27, b"typedef name conflict", b""),
                (b"typedef int t;long t(void);", 19, b"typedef name conflict", b""),
                (b"long t(void);typedef int t;", 25, b"typedef name conflict", b"")):
            with self.subTest(why=why):
                self.assertEqual(self.invoke("bootstrap", stream, 32768, 4096, 1),
                                 (b"", h.diagnostic(at, why, path)))
