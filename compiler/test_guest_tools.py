"""Exercise compiler-sized guest assembler and linker profiles on the host.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
from pathlib import Path
from struct import pack, unpack_from
from hashlib import sha256
import json
import os
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import build_compiler_as
import build_compiler_ld
import guest_seed
import host
import selfhost


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SOURCE_LIMIT = 1024 * 1024
INITIALIZED_LIMIT = 256 * 1024
BSS_LIMIT = 8 * 1024 * 1024
SYMBOL_LIMIT = 4096
FIXUP_LIMIT = 8192
AS_DEFINITIONS = (
    "-DAS_SOURCE_SPACE=1048576", "-DAS_OBJECT_SPACE=262144",
    "-DAS_BSS_LIMIT=8388608", "-DAS_SYMBOLS=4096", "-DAS_FIXUPS=8192")
LD_DEFINITIONS = (
    "-DLD_LIMIT=262144", "-DLD_BSS_LIMIT=8388608",
    "-DLD_SYMBOLS=4096", "-DLD_SITES=8192")


def counted(*objects):
    return b"MDL0" + pack("<I", len(objects)) + b"".join(
        pack("<I", len(obj)) + obj for obj in objects)


def source_frame():
    names, paths = guest_seed.source_manifest(HERE)
    frame = bytearray(paths[0].read_bytes() + b"\x1eH\n")
    for name, path in zip(names[1:], paths[1:]):
        frame.extend(name.encode("ascii") + b"\n" + path.read_bytes() + b"\x1e")
    return bytes(frame)


def object_inventory(obj):
    sections = unpack_from("<H", obj, 2)[0]
    table, symbols = unpack_from("<II", obj, 8)
    rows = [20 + 40 * index for index in range(sections)]
    sizes = {obj[row:row+8].rstrip(b"\0"): unpack_from("<I", obj, row+16)[0]
             for row in rows}
    fixups = sum(unpack_from("<H", obj, row+32)[0] for row in rows)
    return {"bytes": len(obj), "symbols": symbols, "fixups": fixups,
            "table": table, "sections": sizes}


class CompilerToolProfiles(unittest.TestCase):
    def test_builders_select_explicit_profiles_and_names(self):
        for builder, definitions, name, profile in (
                (build_compiler_as, AS_DEFINITIONS, "COMPILER-AS.EXE", {
                    "source_bytes": SOURCE_LIMIT, "initialized_bytes": INITIALIZED_LIMIT,
                    "bss_bytes": BSS_LIMIT, "symbols": SYMBOL_LIMIT, "fixups": FIXUP_LIMIT}),
                (build_compiler_ld, LD_DEFINITIONS, "COMPILER-LD.EXE", {
                    "input_bytes": INITIALIZED_LIMIT, "initialized_bytes": INITIALIZED_LIMIT,
                    "bss_bytes": BSS_LIMIT, "symbols": SYMBOL_LIMIT,
                    "relocations": FIXUP_LIMIT})):
            with self.subTest(tool=name), TemporaryDirectory() as folder, patch.object(
                    builder.guest_tool, "build", return_value=(b"image", {})) as build:
                self.assertEqual(builder.build(Path(folder)), (b"image", {}))
                build.assert_called_once_with(
                    Path(folder), builder.SOURCE, definitions=definitions,
                    filename=name, profile={"name": "production-compiler", **profile},
                    experiment="compiler-" + name.split("-")[1].split(".")[0].lower())

    def test_published_images_record_the_selected_profile(self):
        for builder in (build_compiler_as, build_compiler_ld):
            with self.subTest(tool=builder.FILENAME), TemporaryDirectory() as folder:
                output = Path(folder)
                builder.publish(output)
                image = (output / builder.FILENAME).read_bytes()
                manifest = json.loads((output / "manifest.json").read_bytes())
                self.assertEqual(manifest["experiment"], "compiler-" + builder.SOURCE.stem)
                self.assertEqual(manifest["file"], builder.FILENAME)
                self.assertEqual(manifest["profile"], builder.PROFILE)
                self.assertEqual(manifest["compile_definitions"], list(builder.DEFINITIONS))
                self.assertEqual(manifest["source_sha256"],
                                 sha256(builder.SOURCE.read_bytes()).hexdigest())
                self.assertEqual(manifest["bytes"], len(image))
                self.assertEqual(manifest["sha256"], sha256(image).hexdigest())
                builder.seed.check_program(image, builder.seed.PORT.cpu, builder.SOURCE)
                before = [path.read_bytes() for path in
                          (output / builder.FILENAME, output / "manifest.json")]
                replace = Path.replace

                def fail_manifest(path, target):
                    if target == output / "manifest.json":
                        raise OSError("manifest replacement failed")
                    return replace(path, target)

                with patch.object(Path, "replace", fail_manifest), patch.object(
                        builder, "build", return_value=(b"different", {"sha256": "unused"})):
                    with self.assertRaisesRegex(OSError, "manifest replacement failed"):
                        builder.publish(output)
                self.assertEqual([path.read_bytes() for path in
                                  (output / builder.FILENAME, output / "manifest.json")], before)


class CompilerToolStream(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.work = Path(temporary.name)
        clang = os.environ.get("CLANG", "clang")
        common = [clang, host.NO_DEFAULT_CONFIG, *host.CFLAGS]
        guest_headers = ["-iquote", str(
            build_compiler_as.seed.CORE / build_compiler_as.seed.ENTRY.parent)]
        subprocess.run([*common, *selfhost.SEED_LIMITS, HERE / "linux_cc.c",
                        "-o", cls.work / "CC"], check=True)
        subprocess.run([*common, *AS_DEFINITIONS, *guest_headers, ROOT / "experiments/as/as.c",
                        ROOT / "experiments/as/host_streams.c", "-o", cls.work / "AS"],
                       check=True)
        subprocess.run([*common, *LD_DEFINITIONS, *guest_headers, ROOT / "experiments/ld/ld.c",
                        ROOT / "experiments/as/host_streams.c", "-o", cls.work / "LD"],
                       check=True)

        frame = source_frame()
        translated = subprocess.run([cls.work / "CC", "786432", "65536"], input=frame,
                                    capture_output=True, check=True)
        cls.frame = frame
        cls.raw = translated.stdout
        cls.cc_log = translated.stderr
        cls.compiler_obj = cls.run_tool("AS", cls.raw, INITIALIZED_LIMIT)
        cls.stream_source = (HERE / "guest_stream.s").read_bytes()
        cls.stream_obj = cls.run_tool("AS", cls.stream_source, INITIALIZED_LIMIT)
        cls.collection = counted(cls.compiler_obj, cls.stream_obj)
        cls.image = cls.run_tool("LD", cls.collection, INITIALIZED_LIMIT + 4096)

    @classmethod
    def invoke(cls, tool, data, capacity, status=0):
        result = subprocess.run([cls.work / tool, str(capacity), "65536"], input=data,
                                capture_output=True)
        if result.returncode != status:
            raise AssertionError((tool, result.returncode, status, result.stderr[-1000:]))
        return result

    @classmethod
    def run_tool(cls, tool, data, capacity, status=0):
        result = cls.invoke(tool, data, capacity, status)
        if not status:
            expected = b"assembled\r\n" if tool == "AS" else b"linked\r\n"
            if result.stderr != expected:
                raise AssertionError((tool, result.stderr))
        return result.stdout

    def test_full_guest_compiler_translation_assembles_and_links(self):
        self.assertGreater(len(self.raw), 700 * 1024)
        self.assertLessEqual(len(self.raw), SOURCE_LIMIT)
        self.assertRegex(self.cc_log, rb"source=\d+ assembly=\d+ peak_nodes=\d+\r\ncompiled\r\n$")
        compiler = object_inventory(self.compiler_obj)
        self.assertLessEqual(compiler["bytes"], INITIALIZED_LIMIT)
        self.assertLessEqual(compiler["symbols"], SYMBOL_LIMIT)
        self.assertLessEqual(compiler["fixups"], FIXUP_LIMIT)
        self.assertLessEqual(compiler["sections"].get(b".bss", 0), BSS_LIMIT)
        self.assertEqual(len(self.collection), 16 + len(self.compiler_obj) + len(self.stream_obj))
        self.assertEqual(self.image[:2], b"MZ")
        pe, = unpack_from("<I", self.image, 60)
        self.assertEqual(self.image[pe:pe+4], b"PE\0\0")
        build_compiler_as.seed.check_program(
            self.image, build_compiler_as.seed.PORT.cpu, HERE / "guest.c")

    def test_exact_fit_short_output_and_clean_retry(self):
        padded = self.raw + b"#" + b"x" * (SOURCE_LIMIT - len(self.raw) - 1)
        self.assertEqual(len(padded), SOURCE_LIMIT)
        self.assertEqual(self.run_tool("AS", padded, len(self.compiler_obj)), self.compiler_obj)
        rejected = self.invoke("AS", padded + b"x", INITIALIZED_LIMIT, 1)
        self.assertEqual(rejected.stdout, b"")
        self.assertIn(b"input limit", rejected.stderr)
        short = self.invoke("AS", self.raw, len(self.compiler_obj)-1, 1)
        self.assertEqual(short.stdout, self.compiler_obj[:-1])
        self.assertIn(b"output full", short.stderr)
        self.assertEqual(self.run_tool("AS", self.raw, len(self.compiler_obj)), self.compiler_obj)

        short = self.invoke("LD", self.collection, len(self.image)-1, 1)
        self.assertEqual(short.stdout, self.image[:-1])
        self.assertIn(b"output full", short.stderr)
        self.assertEqual(self.run_tool("LD", self.collection, len(self.image)), self.image)

    def test_large_table_and_bss_boundaries(self):
        entry = b".role program\n.text\n.globl program_main\nprogram_main:\nretq\n"
        labels = b"".join(f"s{i}:\n".encode() for i in range(SYMBOL_LIMIT-1))
        self.run_tool("AS", entry + labels + b"retq\n", INITIALIZED_LIMIT)
        rejected = self.invoke("AS", entry + labels + b"last:\nretq\n", INITIALIZED_LIMIT, 1)
        self.assertIn(b"symbol limit", rejected.stderr)
        calls = entry + b"call program_main\n" * FIXUP_LIMIT
        self.run_tool("AS", calls, INITIALIZED_LIMIT)
        rejected = self.invoke("AS", calls + b"call program_main\n", INITIALIZED_LIMIT, 1)
        self.assertIn(b"fixup limit", rejected.stderr)
        bss = entry + f".bss\n.zero {BSS_LIMIT}\n".encode()
        self.run_tool("AS", bss, INITIALIZED_LIMIT)
        rejected = self.invoke("AS", bss + b".zero 1\n", INITIALIZED_LIMIT, 1)
        self.assertIn(b"section limit", rejected.stderr)

    def test_linker_counted_input_and_aggregate_bss_boundaries(self):
        member = (b".role program\n.text\n.globl capacity_member\ncapacity_member:\nretq\n"
                  b".data\n.zero ")
        small = self.run_tool("AS", member + b"1\n", INITIALIZED_LIMIT)
        desired = INITIALIZED_LIMIT - (20 + len(self.compiler_obj) + len(self.stream_obj))
        fill = desired - (len(small) - 1)
        padding = self.run_tool("AS", member + str(fill).encode() + b"\n", INITIALIZED_LIMIT)
        full = counted(self.compiler_obj, self.stream_obj, padding)
        self.assertEqual(len(full), INITIALIZED_LIMIT)
        self.run_tool("LD", full, INITIALIZED_LIMIT + 4096)
        over = self.invoke("LD", full + b"x", INITIALIZED_LIMIT + 4096, 1)
        self.assertEqual(over.stdout, b"")
        self.assertIn(b"object limit", over.stderr)

        compiler_bss = object_inventory(self.compiler_obj)["sections"].get(b".bss", 0)
        stream_bss = object_inventory(self.stream_obj)["sections"].get(b".bss", 0)
        # LD orders these objects by encoded length.  This small member comes
        # first, followed by the stream and compiler.  The compiler BSS ends
        # four bytes off an eight-byte boundary, so the closest representable
        # aggregate fit is LIMIT-4; one more member byte adds eight after
        # alignment and crosses the limit.
        member_bss = ((BSS_LIMIT - stream_bss - compiler_bss) // 8) * 8
        zero = (b".role program\n.text\n.globl bss_member\nbss_member:\nretq\n.bss\n.zero ")
        exact = self.run_tool("AS", zero + str(member_bss).encode() + b"\n",
                              INITIALIZED_LIMIT)
        self.run_tool("LD", counted(self.compiler_obj, self.stream_obj, exact),
                      INITIALIZED_LIMIT + 4096)
        one_over = self.run_tool(
            "AS", zero + str(member_bss+1).encode() + b"\n", INITIALIZED_LIMIT)
        rejected = self.invoke("LD", counted(self.compiler_obj, self.stream_obj, one_over),
                            INITIALIZED_LIMIT + 4096, 1)
        self.assertEqual(rejected.stdout, b"")
        self.assertIn(b"section limit", rejected.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
