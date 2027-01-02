"""Check the off-box Mega-DOS compiler seed and its native stream ABI.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
from pathlib import Path
import json
import os
import subprocess
import tempfile
import unittest

import compare_guest
import guest_seed
from guest_fixture import HEADER, HEADER_NAME, ROOT, ROOT_NAME, SEED_NAMES, source_frame


HERE = Path(__file__).resolve().parent


class GuestSeedChecks(unittest.TestCase):
    def test_guest_uses_the_exact_no_pragma_linux_include_witness(self):
        self.assertEqual(ROOT, b'#include "answer.h"\n'
                         b'long program_main(void) { return answer(); }\n')
        self.assertEqual(HEADER, b"long answer(void) { return %s; }\n")
        self.assertEqual((ROOT_NAME, HEADER_NAME), ("root.c", "answer.h"))
        first, edited = source_frame(41), source_frame(42)
        self.assertNotIn(b"#pragma", first)
        self.assertEqual(len(first), len(edited))
        differences = [index for index, pair in enumerate(zip(first, edited)) if pair[0] != pair[1]]
        self.assertEqual(differences, [first.index(b"41") + 1])
        self.assertEqual(first[differences[0]], ord("1"))
        self.assertEqual(edited[differences[0]], ord("2"))
        self.assertEqual(SEED_NAMES, ("GUESTCC", "AS", "LD"))

    def test_manifest_matches_the_guest_profile_include_closure(self):
        names, paths = guest_seed.source_manifest(HERE)
        self.assertEqual(names[0], "guest.c")
        self.assertEqual(len(names), 31)
        self.assertEqual([path.relative_to(HERE).as_posix() for path in paths], names)
        hosted = (HERE / "rebuild-sources.txt").read_text().splitlines()
        self.assertEqual(names, [
            {"selfhost.c": "guest.c", "host_limits.h": "guest_limits.h"}.get(name, name)
            for name in hosted])
        result = subprocess.run([
            os.environ.get("CLANG", "clang"), "--no-default-config", "-std=c23", "-M",
            "guest.c"], cwd=HERE, capture_output=True, check=True)
        rule = result.stdout.replace(b"\\\n", b" ")
        target, separator, dependencies = rule.partition(b":")
        self.assertEqual((target.strip(), separator), (b"guest.o", b":"))
        self.assertEqual([os.fsdecode(name) for name in dependencies.split()], names)

    def test_stream_adapter_exports_all_six_calls_and_declares_stack(self):
        source = (HERE / "guest_stream.s").read_bytes()
        self.assertEqual(source.count(b".role program\n"), 1)
        self.assertEqual(source.count(b".stack 262144\n"), 1)
        exports = {line.removeprefix(b".globl ") for line in source.splitlines()
                   if line.startswith(b".globl ")}
        self.assertTrue({b"program_main", b"have_input", b"have_output", b"have_log",
                         b"read_byte", b"write_byte", b"write_log_byte"} <= exports)
        shared = (HERE / "stream.s").read_bytes()
        expected = shared.replace(
            b"# Standalone raw-stream entry for FILTER. See compiler/filter.md.\n",
            b"# Standalone raw-stream entry for the production Mega-DOS compiler seed.\n")
        expected = expected.replace(b".role program\n", b".role program\n.stack 262144\n", 1)
        expected = expected.replace(b".globl have_output\n",
                                    b".globl have_output\n.globl have_log\n", 1)
        expected = expected.replace(b".globl write_byte\n",
                                    b".globl write_byte\n.globl write_log_byte\n", 1)
        self.assertEqual(source, expected)

    def test_coff_adapter_removes_only_declared_native_directives(self):
        compiler = b".role program\n.text\n.globl stream_main\nstream_main:\n retq\n"
        self.assertEqual(guest_seed.coff_compiler(compiler), compiler.removeprefix(
            b".role program\n"))
        stream = (HERE / "guest_stream.s").read_bytes()
        adapted = guest_seed.coff_stream(stream)
        self.assertNotIn(b".role", adapted)
        self.assertNotIn(b".stack", adapted)
        self.assertEqual(len(stream) - len(adapted),
                         len(b".role program\n") + len(b".stack 262144\n"))
        for invalid in (compiler + b".role program\n", compiler.replace(
                b".role program\n", b".role changed\n")):
            with self.assertRaisesRegex(ValueError, "role"):
                guest_seed.coff_compiler(invalid)
        for invalid in (stream + b".stack 4096\n",
                        stream + b".role library\n",
                        stream.replace(b".stack 262144\n", b".stack 4096\n"),
                        stream.replace(b".role program\n.stack 262144\n",
                                       b".stack 262144\n.role program\n")):
            with self.assertRaisesRegex(ValueError, "role|stack"):
                guest_seed.coff_stream(invalid)

    def test_linux_repeat_report_admits_only_the_current_fixed_point(self):
        names = (HERE / "rebuild-sources.txt").read_text().splitlines()
        root = HERE / names[0]
        headers = [{"name": name, **guest_seed.linux.identity((HERE / name).read_bytes())}
                   for name in names[1:]]
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            compiler = directory / "CC"
            compiler.write_bytes(b"counted compiler")
            compiler.chmod(0o700)
            image = guest_seed.linux.identity(compiler.read_bytes())
            report_path = directory / "report.json"
            report = {
                "action": "rebuild", "status": "published", "output": str(compiler),
                "publication": {"image": "image", "destination": str(compiler)},
                "artifacts": {"image": {**image, "producer": "link compiler"}},
                "input_compiler": {"path": str(directory / "generation-2"), **image},
                "qualification": {
                    "status": "passed", "translator": {"path": str(compiler), **image},
                    "translations": {name: {} for name in
                                     ("witness-41", "witness-42", "witness-malformed",
                                      "witness-restored")},
                    "reproduced": [{"original": "witness-42" + suffix,
                                    "restored": "witness-restored" + suffix}
                                   for suffix in (".h", ".frame", ".raw.s", ".elf.s",
                                                  ".o", ".elf")]},
                "source_manifest": guest_seed.linux.identity(
                    (HERE / "rebuild-sources.txt").read_bytes()),
                "translation": {"root": guest_seed.linux.identity(root.read_bytes()),
                                "headers": headers}}
            report_path.write_text(json.dumps(report))
            admitted = guest_seed.linux_repeat_input(compiler, report_path, HERE)
            self.assertEqual(admitted[0], compiler.read_bytes())
            self.assertEqual(admitted[1]["report"], {
                "path": str(report_path.resolve()),
                **guest_seed.linux.identity(report_path.read_bytes())})

            report["translation"]["headers"][1]["sha256"] = "0" * 64
            report_path.write_text(json.dumps(report))
            with self.assertRaisesRegex(ValueError, "source closure"):
                guest_seed.linux_repeat_input(compiler, report_path, HERE)

    def test_qemu_report_comparison_checks_every_guest_product(self):
        product = {field: {"bytes": index, "sha256": str(index) * 64}
                   for index, field in enumerate(compare_guest.PRODUCTS, 1)}
        builds = {name: dict(product) for name in compare_guest.BUILDS}
        builds["answer-41-retry"] = {**builds["answer-41-retry"], "reproduced": True}
        common = {
            "outcome": "passed", "buildchain": {"revision": "r", "dirty": []},
            "core": {"revision": "c", "dirty": False},
            "compiler_build": {"image": {"bytes": 1, "sha256": "a" * 64},
                               "report": {"bytes": 2, "sha256": "b" * 64}},
            "seed": {name: {"bytes": 3, "sha256": "c" * 64}
                     for name in ("GUESTCC", "AS", "LD")},
            "guest_results": {
                "tools": {name: {"bytes": 3, "sha256": "c" * 64}
                          for name in ("GUESTCC", "AS", "LD")},
                "builds": builds,
                "failures": {
                    "missing_header": {field: product["frame"] for field in
                                       ("frame", "input", "assembly", "diagnostic")},
                    "short_output": {field: product["frame"] for field in
                                     ("frame", "input", "prefix", "diagnostic")}}}}
        with tempfile.TemporaryDirectory() as directory:
            paths = [Path(directory) / name for name in ("q10.json", "q11.json")]
            for path, profile in zip(paths, ("qemu10", "qemu11")):
                path.write_text(json.dumps({**common, "engine_profile": profile}))
            self.assertEqual(compare_guest.compare(*paths)["engine_profiles"],
                             ["qemu10", "qemu11"])
            changed = json.loads(paths[1].read_text())
            changed["guest_results"]["builds"]["answer-42"]["exe"]["sha256"] = "0" * 64
            paths[1].write_text(json.dumps(changed))
            with self.assertRaisesRegex(ValueError, "differ"):
                compare_guest.compare(*paths)


if __name__ == "__main__":
    unittest.main()
