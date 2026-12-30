"""Measure both complete Stage 0 chains on the host. See README.md.

The counters live only in the host fixtures. Core checks the unmodified
guest tools independently. Mega-DOS contributors and OpenAI Codex. MIT.
"""
from pathlib import Path
from struct import pack_into, unpack_from
import subprocess
import unittest

import build_cc as builder
from bootstrap_test import ARENA, DESTINATIONS, RESERVES, BootstrapTools, check_arena

HERE = Path(__file__).resolve().parent
TOOLS = {"cc": HERE, "as": HERE.parent / "as", "ld": HERE.parent / "ld"}

# Count actual table slots, including internal names absent from COFF.
LIMITS = {
    "cc": {"functions": 128, "constants": 32, "fields": 16, "fields2": 16,
           "byte_objects": 8, "wide_objects": 16, "globals": 64},
    "as": {"symbols": 2048, "fixups": 4096},
    "ld": {"coff": 1024, "relocations": 4096, "bss": 768 * 1024},
}
PROGRAM = b"long program_main(void) { return 29; }\n"
ENTRY = b".text\n.globl program_main\nprogram_main:\n"


class Capacity(BootstrapTools):
    @classmethod
    def build_tools(cls, flags):
        for chain, runtime in (("seed", "../as/host_streams.c"),
                               ("replacement", "../ld/bootstrap_host.c")):
            variant = ["-DREPLACEMENT"] if chain == "replacement" else []
            for tool, folder in TOOLS.items():
                source = folder / (tool + ".c" if chain == "seed" else "bootstrap.c")
                subprocess.run([*flags, *variant, f'-DTOOL_SOURCE="{source}"',
                                f'-DHOST_RUNTIME="{runtime}"', "-DCOUNT_" + tool.upper(),
                                HERE / "counters.c", HERE / "capacity_main.c",
                                "-o", cls.work / (chain + "-" + tool)], check=True)

    def counts(self, stage, counters):
        used = {}
        for field in counters.split():
            key, counts = field.decode().split("=")
            used[key], capacity = map(int, counts.split("/"))
            self.assertEqual(capacity, LIMITS[stage][key], key)
            self.assertLessEqual(used[key], capacity, key)
        self.assertEqual(used.keys(), LIMITS[stage].keys())
        return used

    def measure(self, chain, tool, source, *, report=True):
        remaining = {}
        data = source
        products = []
        for stage, limit in zip(("cc", "as", "ld"), DESTINATIONS[tool]):
            data, log = self.invoke(chain + "-" + stage, data, limit)
            products.append(data)
            self.assertTrue(data)
            self.assertLessEqual(len(data), limit)
            diagnostic, counters = log.split(b"capacity ")
            if stage == "cc":
                remaining["arena"] = check_arena(source, data, diagnostic, chain)
            else:
                self.assertEqual(diagnostic, b"assembled\r\n" if stage == "as" else b"linked\r\n")
            counts = self.counts(stage, counters)
            if stage == "ld":
                self.check_object(products[1], counts)
            for key, used in counts.items():
                remaining[key] = LIMITS[stage][key] - used

        builder.seed.check_program(products[2], builder.seed.PORT.cpu, TOOLS[tool] / "bootstrap.c")
        if report:
            print(f"{chain} {tool.upper()} source={len(source)} free:",
                  *(f"{k}={v}" for k, v in remaining.items()),
                  *(f"{label}={limit-len(product)}" for label, limit, product in
                    zip(("assembly", "object", "image"), DESTINATIONS[tool], products)))
        return products

    def check_object(self, obj, counts):
        # Local branches consume assembler fixups even when absent from COFF.
        # Check LD's counts independently against AS's actual section records.
        sections = unpack_from("<H", obj, 2)[0]
        rows = [20 + 40*i for i in range(sections)]
        bss = sum(unpack_from("<I", obj, at + 16)[0] for at in rows
                  if obj[at:at+8] == b".bss\0\0\0\0")
        relocations = sum(unpack_from("<H", obj, at + 32)[0] for at in rows)
        symbols = unpack_from("<I", obj, 12)[0]
        self.assertEqual(counts, dict(coff=symbols, relocations=relocations, bss=bss))

    def test_complete_replacements(self):
        for tool, folder in TOOLS.items():
            source = (folder / "bootstrap.c").read_bytes()
            for chain in RESERVES:
                with self.subTest(tool=tool, chain=chain):
                    self.measure(chain, tool, source)

    def test_source_can_cross_former_limits(self):
        for chain in RESERVES:
            for tool, kib in (("cc", 64), ("as", 32), ("ld", 16)):
                with self.subTest(chain=chain, tool=tool):
                    padded = PROGRAM.rjust(kib * 1024 + 1)
                    self.assertEqual(self.measure(chain, tool, padded, report=False),
                                     self.measure(chain, tool, PROGRAM, report=False))

    def test_dense_function_and_padding_cost_different_amounts(self):
        # Use the #45 function with external linkage so the host compiler
        # can also build the variant without an unused-static diagnostic.
        original = (HERE / "bootstrap.c").read_bytes()
        function = b"\n       long trial(long x){" + b"x=x*3+6;" * 69 + b"return x;}\n"
        dense = original + function
        padded = original.ljust(len(dense))
        for chain, reserve in RESERVES.items():
            with self.subTest(chain=chain):
                def translate(source):
                    asm, log = self.invoke(chain + "-cc", source, DESTINATIONS["cc"][0])
                    return asm, log.split(b"capacity ")[0]

                plain, _ = translate(original)
                blank, _ = translate(padded)
                self.assertEqual(plain, blank)
                code, diagnostic = translate(dense)
                self.assertGreater(len(code), len(blank))
                free = ARENA - len(dense) - len(code)
                print(f"{chain} dense CC source={len(dense)} assembly={len(code)} "
                      f"free={free} margin={free-reserve}")
                # Compare the guard with independent byte accounting. Future
                # code generation can change the margin in either direction.
                if free < reserve:
                    with self.assertRaisesRegex(AssertionError, f"{free} bytes free, needs {reserve}"):
                        check_arena(dense, code, diagnostic, chain)
                else:
                    self.assertEqual(check_arena(dense, code, diagnostic, chain), free)

    def test_cc_declaration_tables(self):
        def names(n):
            return b",".join(f"x{i}".encode() for i in range(n))

        def declarations(key, count):
            if key == "constants":
                return b"enum {" + names(count) + b"};\n"
            if key == "fields":
                return b"struct a {char s[4]; unsigned " + names(count-1) + b";};\n"
            if key == "fields2":
                return declarations("fields", 2) + b"struct b {unsigned " + names(count) + b";};\n"
            header, decl = {
                "byte_objects": (b"typedef unsigned char uint8_t;\n", "static uint8_t x{}[1];\n"),
                "wide_objects": (b"typedef unsigned long uint64_t;\n", "static uint64_t x{}[1];\n"),
                "globals": (b"", "static unsigned x{};\n"),
            }[key]
            return header + b"".join(decl.format(i).encode() for i in range(count))

        for chain in RESERVES:
            for key, error in (("constants", b"excess constant"), ("fields", b"excess field"),
                               ("fields2", b"excess field"), ("globals", b"excess scalar"),
                               ("byte_objects", b"byte object limit"), ("wide_objects", b"wide array limit")):
                with self.subTest(chain=chain, table=key):
                    limit = LIMITS["cc"][key]
                    full = declarations(key, limit) + PROGRAM
                    product, log = self.invoke(chain + "-cc", full, 16384)
                    self.assertTrue(product)
                    self.assertEqual(self.counts("cc", log.split(b"capacity ")[1])[key], limit)
                    extra = declarations(key, limit+1) + PROGRAM
                    out, log = self.invoke(chain + "-cc", extra, 16384, status=1)
                    self.assertEqual(out, b"")
                    self.assertIn(error, log)

    def test_output_boundaries(self):
        for chain in RESERVES:
            data = PROGRAM
            for stage, limit in zip(("cc", "as", "ld"), DESTINATIONS["cc"]):
                with self.subTest(chain=chain, stage=stage):
                    tool = chain + "-" + stage
                    full, log = self.invoke(tool, data, limit)
                    self.assertTrue(full)
                    prefix, failure = self.invoke(tool, data, len(full)-1, status=1)
                    self.assertEqual(prefix, full[:-1])
                    self.assertNotIn(b"capacity ", failure)
                    # Discard the failed prefix. Only advance after an exact-fit retry.
                    self.assertEqual(self.invoke(tool, data, len(full)), (full, log))
                    data = full

    def test_as_and_ld_workspaces(self):
        prelude = ENTRY + b"retq\n.data\n.zero "
        limit = 128 * 1024
        for chain in RESERVES:
            with self.subTest(chain=chain):
                assembler, linker = chain + "-as", chain + "-ld"
                small, _ = self.invoke(assembler, prelude + b"1\n", limit)
                fill = limit - len(small) + 1
                exact = (prelude + str(fill).encode() + b"\n").ljust(448 * 1024)
                obj, _ = self.invoke(assembler, exact, limit)
                self.assertEqual(len(obj), limit)
                image, _ = self.invoke(linker, obj, 132 * 1024)
                self.assertTrue(image)
                for tool, data, error in (
                    (assembler, exact + b" ", b"input limit"),
                    (assembler, prelude + str(fill+1).encode() + b"\n", b"object limit"),
                    (linker, obj + b"x", b"object limit"),
                ):
                    out, log = self.invoke(tool, data, 132 * 1024, status=1)
                    self.assertEqual(out, b"")
                    self.assertIn(error, log)

    def test_cc_workspace(self):
        # The stream runtime is emitted last, after temporary frame space
        # has been reclaimed. Thus the final byte is also the high-water mark.
        source = b"long stream_main(void) { return 29; }\n"
        for chain in RESERVES:
            with self.subTest(chain=chain):
                tool = chain + "-cc"
                assembly, _ = self.invoke(tool, source, 16384)
                full = source.rjust(ARENA - len(assembly))
                out, log = self.invoke(tool, full, 16384)
                self.assertEqual(out, assembly)
                self.assertIn(f"arena={ARENA} ".encode(), log)
                out, log = self.invoke(tool, b" " + full, 16384, status=1)
                self.assertEqual(out, b"")
                self.assertIn(b"arena exhausted", log)

    def test_linker_relocation_limit(self):
        # AS cannot emit 4,097 fixups. Reserve five instruction bytes for
        # another call, then append a complete relocation before the symbols.
        source = ENTRY + b"call program_main\n" * 4096 + b"retq\n" * 5
        for chain in RESERVES:
            with self.subTest(chain=chain):
                full, _ = self.invoke(chain + "-as", source, 128*1024)
                _, log = self.invoke(chain + "-ld", full, 132*1024)
                self.assertIn(b"relocations=4096/4096", log)
                table, = unpack_from("<I", full, 8)
                size, raw, fixups = unpack_from("<III", full, 20 + 16)
                self.assertEqual(size, 5 * 4097)
                self.assertEqual(table, fixups + 4096 * 10)
                extra = bytearray(full)
                extra[raw+size-5:raw+size] = full[raw:raw+5]
                extra[table:table] = full[fixups:fixups+10]
                pack_into("<I", extra, table, size-4)
                pack_into("<H", extra, 20+32, 4097)
                pack_into("<I", extra, 8, table+10)
                out, log = self.invoke(chain + "-ld", extra, 132*1024, status=1)
                self.assertEqual(out, b"")
                self.assertIn(b"relocation extent", log)

    def test_table_boundaries(self):
        functions = PROGRAM + b"".join(f"long f{i}(void){{return 1;}}\n".encode()
                                       for i in range(127))
        labels = ENTRY + b"".join(f"s{i}:\n".encode() for i in range(2047))
        call = b"call program_main\n"
        for chain in RESERVES:
            for stage, key, full, extra, error in (
                ("cc", "functions", functions, b"long last(void){return 1;}", b"function limit"),
                ("as", "symbols", labels + b"retq\n", b"last:\nretq\n", b"symbol limit"),
                ("as", "fixups", ENTRY + call * 4096, call, b"fixup limit"),
            ):
                with self.subTest(chain=chain, table=key):
                    tool = chain + "-" + stage
                    product, log = self.invoke(tool, full, 128*1024)
                    counts = self.counts(stage, log.split(b"capacity ")[1])
                    self.assertEqual(counts[key], LIMITS[stage][key])
                    self.assertTrue(product)
                    out, log = self.invoke(tool, full + extra, 128*1024, status=1)
                    self.assertEqual(out, b"")
                    self.assertIn(error, log)

    def test_linker_symbol_limit(self):
        names = b"".join(f".globl s{i}\ns{i}:\n".encode() for i in range(1023))
        for chain in RESERVES:
            with self.subTest(chain=chain):
                obj, _ = self.invoke(chain + "-as", ENTRY + names + b"retq\n", 128*1024)
                _, log = self.invoke(chain + "-ld", obj, 132*1024)
                self.assertIn(b"coff=1024/1024", log)
                obj, _ = self.invoke(chain + "-as", ENTRY + names + b".globl x\nx:\nretq\n", 128*1024)
                out, log = self.invoke(chain + "-ld", obj, 132*1024, status=1)
                self.assertEqual(out, b"")
                self.assertIn(b"object bounds", log)

    def test_bss_limit(self):
        full = ENTRY + b"retq\n.bss\n.zero 786432\n"
        for chain in RESERVES:
            with self.subTest(chain=chain):
                obj, _ = self.invoke(chain + "-as", full, 1024)
                _, log = self.invoke(chain + "-ld", obj, 4096)
                self.assertIn(b"bss=786432/786432", log)
                out, log = self.invoke(chain + "-as", full + b".zero 1\n", 1024, status=1)
                self.assertEqual(out, b"")
                self.assertIn(b"section limit", log)
                # AS won't emit that object. Increase the second section by one byte.
                too_big = bytearray(obj)
                self.assertEqual(obj[60:68], b".bss\0\0\0\0")
                pack_into("<I", too_big, 60 + 16, 786433)
                out, log = self.invoke(chain + "-ld", too_big, 4096, status=1)
                self.assertEqual(out, b"")
                self.assertIn(b"section fields", log)

    def test_reserve_counts_source_and_generated_bytes(self):
        for chain, reserve in RESERVES.items():
            with self.subTest(chain=chain):
                products = self.measure(chain, "cc", PROGRAM, report=False)
                exact = PROGRAM.rjust(ARENA - reserve - len(products[0]))
                self.assertEqual(self.measure(chain, "cc", exact, report=False), products)
                # CC can still translate this. The build must reject the lost reserve.
                message = f"{chain} CC has {reserve-1} bytes free, needs {reserve} in reserve"
                with self.assertRaisesRegex(AssertionError, message):
                    self.measure(chain, "cc", b" " + exact, report=False)


if __name__ == "__main__":
    unittest.main(verbosity=2)
