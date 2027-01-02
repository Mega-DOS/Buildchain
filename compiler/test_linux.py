"""Run native AMD64 Linux programs through production CC.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from shutil import copy2, copytree, which


HERE = Path(__file__).resolve().parent


class LinuxChecks(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.work = Path(workspace.name)
        self.exe = self.work / "program"

    def build(self, *sources, options=(), output=None, environment=None):
        return subprocess.run([sys.executable, "-B", HERE / "linux.py", "-o", output or self.exe,
                               *options, *sources], capture_output=True, timeout=60,
                              env=environment)

    def run_program(self, data=b"", output=subprocess.PIPE, input_stream=None,
                    diagnostics=subprocess.PIPE):
        with tempfile.TemporaryFile() as result:
            fd = result.fileno()
            run = subprocess.run([self.exe, str(fd)], pass_fds=(fd,), stdin=input_stream,
                                 input=data if input_stream is None else None,
                                 stdout=output, stderr=diagnostics, timeout=10)
            result.seek(0)
            return run.returncode, run.stdout, run.stderr, result.read()

    def source(self, name, contents):
        path = self.work / name
        path.write_bytes(contents)
        return path

    def source_at(self, name, body, mark, offset):
        request = b"#pragma megados role program\n/*"
        tail = b"*/\n"
        padding = offset - len(request) - len(tail) - body.index(mark)
        self.assertGreaterEqual(padding, 0)
        contents = request + b"x" * padding + tail + body
        self.assertEqual(contents.index(mark), offset)
        return self.source(name, contents)

    def test_witness_keeps_the_high_word_of_the_result(self):
        built = self.build(HERE / "witness.c")
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000100000001\n"))

        witness = (HERE / "witness.c").read_bytes()
        edited = self.source("changed.c", witness.replace(b"1 + bump", b"2 + bump"))
        built = self.build(edited)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000100000002\n"))

    def test_hosted_source_offsets_cross_the_16_bit_boundary(self):
        alias = (b"typedef long edge_alias;\n"
                 b"long program_main(void) { edge_alias value = 7; return value; }\n")
        for offset in (65535, 65536):
            with self.subTest(alias_offset=offset):
                source = self.source_at(f"alias-{offset}.c", alias, b"edge_alias", offset)
                built = self.build(source)
                self.assertEqual(built.returncode, 0, built.stderr.decode())
                self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000007\n"))

        names = (b"typedef long far_alias;\n"
                 b"struct far_record { far_alias far_field; };\n"
                 b"static struct far_record far_object;\n"
                 b"enum far_enum { far_zero, far_one };\n"
                 b"long far_helper(struct far_record *far_parameter) {\n"
                 b"    far_alias far_local = far_parameter->far_field;\n"
                 b"    return far_local + far_one;\n}\n"
                 b"long program_main(void) { return far_helper(&far_object); }\n")
        source = self.source_at("wide-offsets.c", names, b"far_alias", 70000)
        built = self.build(source)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000001\n"))

    def test_private_checkout_metacharacters_and_hostile_include_paths(self):
        checkout = self.work / "checkout-'\"$\\\t"
        compiler = checkout / "compiler"
        copytree(HERE, compiler, ignore=lambda _directory, names: {
            name for name in names if name == "__pycache__"
        })
        adapter = checkout / "experiments" / "ld" / "bootstrap_host.c"
        adapter.parent.mkdir(parents=True)
        copy2(HERE.parent / "experiments" / "ld" / "bootstrap_host.c", adapter)
        script = compiler / "linux.py"
        source = compiler / "witness.c"
        self.exe = self.work / "metachar-program"

        def build(environment=None):
            return subprocess.run([sys.executable, "-B", script, "-o", self.exe, source],
                                  capture_output=True, timeout=60, env=environment)

        built = build()
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000100000001\n"))
        saved = self.exe.read_bytes()

        missing = compiler / "parts" / "tokens.inc"
        missing.unlink()
        fallback = self.work / "ambient" / "parts" / "tokens.inc"
        fallback.parent.mkdir(parents=True)
        copy2(HERE / "parts" / "tokens.inc", fallback)
        hostile = os.environ.copy()
        for variable in ("CPATH", "C_INCLUDE_PATH", "CPLUS_INCLUDE_PATH", "OBJC_INCLUDE_PATH"):
            hostile[variable] = str(fallback.parent.parent)
        hostile["CCC_OVERRIDE_OPTIONS"] = f"+-isystem +{fallback.parent.parent}"

        refused = build(hostile)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn(b"parts/tokens.inc", refused.stderr)
        self.assertEqual(self.exe.read_bytes(), saved)
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000100000001\n"))

        copy2(HERE / "parts" / "tokens.inc", missing)
        (fallback.parent.parent / "assert.h").write_text(
            "#error ambient include path reached compiler bootstrap\n", encoding="ascii")
        retried = build(hostile)
        self.assertEqual(retried.returncode, 0, retried.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000100000001\n"))
        evidence = Path(retried.stdout.decode().strip())
        report = json.loads((evidence / "report.json").read_text())
        self.assertEqual(report["compiler_environment"]["unset"],
                         ["CPATH", "C_INCLUDE_PATH", "CPLUS_INCLUDE_PATH",
                          "OBJC_INCLUDE_PATH", "CCC_OVERRIDE_OPTIONS"])
        support = {Path(path) for path in report["support_sources"]}
        self.assertIn((compiler / "cc.c").resolve(), support)
        self.assertEqual(len(support), 28)
        dependencies = (evidence / "compiler.sources").read_bytes()
        self.assertIn(b"cc.o: cc.c", dependencies)
        self.assertNotIn(str(checkout).encode(), dependencies)
        names = dependencies.replace(b"\\\n", b" ").partition(b":")[2].split()
        self.assertEqual(len(names), 26)
        discovery = next(stage for stage in report["stages"]
                         if stage["stage"] == "identify compiler sources")
        self.assertIn("-M", discovery["argv"])
        self.assertNotIn("-MM", discovery["argv"])
        for stage_name in ("identify compiler sources", "bootstrap", "runtime"):
            stage = next(row for row in report["stages"] if row["stage"] == stage_name)
            self.assertIn("--no-default-config", stage["argv"])

    def test_clang_identification_ignores_private_default_config(self):
        system_clang = Path(which(os.environ.get("CLANG", "clang"))).resolve()
        clean = subprocess.run([system_clang, "--no-default-config", "--version"],
                               capture_output=True, check=True)
        target = next(line for line in clean.stdout.splitlines() if line.startswith(b"Target: "))
        triple = target.removeprefix(b"Target: ").decode()

        private = self.work / "private-clang"
        private.mkdir()
        clang = private / "clang"
        clang.write_text(f"#!/bin/sh\nexec {system_clang} --config-user-dir={private} \"$@\"\n",
                         encoding="ascii")
        clang.chmod(0o755)
        config = private / f"{triple}-clang.cfg"
        config.write_text("--target=aarch64-unknown-linux-gnu\n", encoding="ascii")
        hostile = os.environ.copy()
        configured = subprocess.run([clang, "--version"], capture_output=True, check=True,
                                    env=hostile)
        self.assertIn(b"Target: aarch64-unknown-linux-gnu\n", configured.stdout)
        self.assertIn(str(config).encode(), configured.stdout)

        hostile["CCC_OVERRIDE_OPTIONS"] = "+--target=powerpc64-unknown-linux-gnu"
        built = self.build(HERE / "witness.c", options=("--clang", clang), environment=hostile)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        evidence = Path(built.stdout.decode().strip())
        version = (evidence / "clang.version").read_bytes()
        self.assertIn(target + b"\n", version)
        self.assertNotIn(b"Configuration file:", version)
        report = json.loads((evidence / "report.json").read_text())
        identified = next(stage for stage in report["stages"] if stage["stage"] == "identify clang")
        self.assertEqual(identified["argv"], [str(clang), "--no-default-config", "--version"])
        for tool in ("as", "ld", "objcopy"):
            identified = next(stage for stage in report["stages"]
                              if stage["stage"] == f"identify {tool}")
            self.assertEqual(identified["argv"], [report["tools"][tool]["path"], "--version"])
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000100000001\n"))

    def test_link_separately_translated_caller_and_edited_helper(self):
        role = b"#pragma megados role program\n"
        caller = self.source("caller.c", role + b"long helper(long);\n"
                             b"long program_main(void) { return 1 + helper(40); }\n")
        for source, answer in ((b"x + 1", b"000000000000002a\n"),
                               (b"x + 2", b"000000000000002b\n")):
            with self.subTest(helper=source):
                helper = self.source("helper.c", role + b"long helper(long x) { return " +
                                     source + b"; }\n")
                built = self.build(caller, helper)
                self.assertEqual(built.returncode, 0, built.stderr.decode())
                self.assertEqual(self.run_program(), (0, b"", b"", answer))

    def test_program_definitions_cannot_interpose_on_the_runtime(self):
        entry = self.source("entry.c", b"long dprintf(void) { return 17; }\n"
                            b"long program_main(void) { return dprintf(); }\n")
        writer = self.source("writer.c", b"long write(void) { return 1; }\n")
        for files, options, data, expected in (
            ((entry,), (), b"", (0, b"", b"", b"0000000000000011\n")),
            ((HERE / "filter.c", HERE / "transform.c", writer), ("--stream",),
             b"\x00\xff", (0, b"\x01\x00", b"", b"0000000000000000\n")),
        ):
            with self.subTest(sources=files):
                built = self.build(*files, options=options)
                self.assertEqual(built.returncode, 0, built.stderr.decode())
                self.assertEqual(self.run_program(data), expected)

    def test_reject_output_aliases_before_building(self):
        original = b"long program_main(void) { return 7; }\n"
        for kind in ("same path", "symlink", "hardlink", "missing parents"):
            with self.subTest(kind=kind):
                source = self.source("input.c", original)
                output = self.work / kind
                if kind == "same path":
                    output = source
                elif kind == "symlink":
                    output.symlink_to(source)
                elif kind == "hardlink":
                    os.link(source, output)
                else:
                    output = self.work / "newdir" / "child" / ".." / ".." / source.name
                    self.assertFalse(output.parent.exists())
                refused = self.build(source, output=output)
                self.assertEqual(source.read_bytes(), original)
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn(b"output aliases input source", refused.stderr)
                self.assertEqual(refused.stdout, b"")
                self.assertEqual(list(self.work.glob(f".{output.name}.*")), [])
                self.assertTrue(output.samefile(source))

    def test_parent_symlink_and_dot_dot_share_one_destination(self):
        actual_parent = self.work.resolve() / "other"
        target = actual_parent / "sub"
        target.mkdir(parents=True)
        link = self.work / "link"
        link.symlink_to(target, target_is_directory=True)
        output = link / ".." / "program"
        self.exe = actual_parent / "program"

        built = self.build(HERE / "witness.c", output=output)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        evidence = Path(built.stdout.decode().strip())
        self.assertEqual(evidence.parent, actual_parent)
        report = json.loads((evidence / "report.json").read_text())
        self.assertEqual(report["output"], str(self.exe))
        self.assertEqual(report["stages"][-1]["destination"], str(self.exe))
        self.assertTrue(output.samefile(self.exe))
        self.assertFalse((self.work / "program").exists())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000100000001\n"))

    def test_publication_keeps_executable_permissions_and_clears_special_bits(self):
        source = self.source("new.c", b"long program_main(void) { return 7; }\n")
        for old_mode in (0o600, 0o6751):
            with self.subTest(old_mode=oct(old_mode)):
                self.exe.write_bytes(b"placeholder")
                self.exe.chmod(old_mode)
                built = self.build(source)
                self.assertEqual(built.returncode, 0, built.stderr.decode())
                mode = stat.S_IMODE(self.exe.stat().st_mode)
                self.assertEqual(mode & 0o7000, 0)
                if old_mode & 0o111:
                    self.assertEqual(mode, 0o751)
                else:
                    self.assertTrue(mode & 0o111)
                self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000007\n"))

    def test_require_one_selected_entry_without_arguments(self):
        parameterized = self.source("parameterized.c", b"long stream_main(long x) { return x; }\n")
        missing = self.source("missing.c", b"long helper(void) { return 7; }\n")
        first = self.source("first.c", b"long stream_main(void) { return 1; }\n")
        second = self.source("second.c", b"long stream_main(void) { return 2; }\n")
        for files in ((parameterized,), (missing,), (first, second)):
            with self.subTest(sources=files):
                refused = self.build(*files, options=("--stream",))
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn(b"expected exactly one no-argument entry: stream_main", refused.stderr)
                self.assertFalse(self.exe.exists())
                evidence = Path(refused.stdout.decode().strip())
                report = json.loads((evidence / "report.json").read_text())
                self.assertNotIn("link", [stage["stage"] for stage in report["stages"]])

        built = self.build(first, options=("--stream",))
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000001\n"))

    def test_publish_rejections_record_the_candidate_and_keep_the_saved_image(self):
        built = self.build(HERE / "witness.c")
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        original = self.exe.read_bytes()
        edited = self.source("corrected.c", b"long program_main(void) { return 7; }\n")
        destination_dir = self.work / "directory"
        destination_dir.mkdir()
        destination_link = self.work / "symlink"
        destination_link.symlink_to(self.exe)

        candidates = []
        for destination in (destination_dir, destination_link):
            with self.subTest(destination=destination.name):
                refused = self.build(edited, output=destination)
                self.assertNotEqual(refused.returncode, 0)
                evidence = Path(refused.stdout.decode().strip())
                report = json.loads((evidence / "report.json").read_text())
                self.assertIn("output is not a regular file", report["error"] or "")
                stage = report["stages"][-1]
                self.assertEqual((stage["stage"], stage["returncode"]), ("publish", 1))
                self.assertEqual(stage["destination"], str(destination))
                self.assertGreater(stage["elapsed_ns"], 0)
                candidate = (evidence / "image").read_bytes()
                candidates.append(candidate)
                self.assertEqual(report["artifacts"]["image"],
                                 {"bytes": len(candidate), "sha256": hashlib.sha256(candidate).hexdigest()})
                self.assertNotIn("report.json", report["artifacts"])
                self.assertEqual(self.exe.read_bytes(), original)
                self.assertEqual(self.run_program(), (0, b"", b"", b"0000000100000001\n"))

        self.assertTrue(destination_dir.is_dir())
        self.assertTrue(destination_link.is_symlink())
        rebuilt = self.build(edited)
        self.assertEqual(rebuilt.returncode, 0, rebuilt.stderr.decode())
        self.assertEqual(candidates, [self.exe.read_bytes()] * 2)
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000007\n"))

    def test_failed_builds_keep_the_prior_image_and_mode_until_retry(self):
        built = self.build(HERE / "witness.c")
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.exe.chmod(0o751)
        original = self.exe.read_bytes()
        malformed = self.source("malformed.c", b"long program_main(void) { return ; }\n")
        unresolved = self.source("unresolved.c", b"long absent(void);\n"
                                 b"long program_main(void) { return absent(); }\n")
        edited = self.source("corrected.c", b"long program_main(void) { return 7; }\n")

        for src, options, diagnostic, size in (
            (malformed, (), b"byte 33 - expected identifier\r\n", 0),
            (unresolved, (), b"undefined reference to", None),
            (edited, ("--assembly-limit", "8"), b"output full\r\n", 8),
        ):
            with self.subTest(source=src.name):
                refused = self.build(src, options=options)
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn(diagnostic, refused.stderr)
                evidence = Path(refused.stdout.decode().strip())
                if size is not None:
                    self.assertEqual((evidence / "0.s").stat().st_size, size)
                self.assertEqual(self.exe.read_bytes(), original)
                self.assertEqual(stat.S_IMODE(self.exe.stat().st_mode), 0o751)
                self.assertEqual(self.run_program(), (0, b"", b"", b"0000000100000001\n"))

        rebuilt = self.build(edited)
        self.assertEqual(rebuilt.returncode, 0, rebuilt.stderr.decode())
        self.assertEqual(stat.S_IMODE(self.exe.stat().st_mode), 0o751)
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000007\n"))

    def test_counted_filter_bytes_and_result_use_separate_streams(self):
        original = HERE / "transform.c"
        updated = self.source("transform.c", original.read_bytes().replace(b"byte + 1", b"byte + 2"))
        data = b"\x00\xfe\xff\x01\x00\r\n"
        for helper, expected in ((original, b"\x01\xff\x00\x02\x01\x0e\x0b"),
                                 (updated, b"\x02\x00\x01\x03\x02\x0f\x0c")):
            with self.subTest(expected=expected):
                built = self.build(HERE / "filter.c", helper, options=("--stream",))
                self.assertEqual(built.returncode, 0, built.stderr.decode())
                self.assertEqual(self.run_program(data), (0, expected, b"", b"0000000000000000\n"))
                self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000000\n"))

        reader, writer = os.pipe()
        os.close(reader)
        with os.fdopen(writer, "wb") as closed_pipe:
            self.assertEqual(self.run_program(data, output=closed_pipe),
                             (0, None, b"", b"0000000000000002\n"))

    def test_stream_grants_require_the_correct_descriptor_direction(self):
        source = self.source("grants.c", b"long have_input(void);\nlong have_output(void);\n"
                             b"long have_log(void);\nlong stream_main(void) {\n"
                             b"return have_input() + 2 * have_output() + 4 * have_log();\n}\n")
        built = self.build(source, options=("--stream",))
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000007\n"))
        path = self.work / "redirected"
        with path.open("wb") as write_only, path.open("rb") as read_only:
            for redirect, answer in (
                ({"input_stream": write_only}, b"0000000000000006\n"),
                ({"output": read_only}, b"0000000000000005\n"),
                ({"diagnostics": read_only}, b"0000000000000003\n"),
            ):
                with self.subTest(redirect=list(redirect)):
                    status, _, _, result = self.run_program(**redirect)
                    self.assertEqual((status, result), (0, answer))

        path_only = os.open(path, os.O_PATH)
        try:
            status, _, _, result = self.run_program(input_stream=path_only)
            self.assertEqual((status, result), (0, b"0000000000000006\n"))
        finally:
            os.close(path_only)

    def test_report_identifies_the_translator_and_unedited_assembly(self):
        source = self.source("ordinary.c", b"#pragma megados role program\n"
                             b"struct small { unsigned x; };\nstruct wide { long x; };\n"
                             b"static struct small a;\nstatic struct wide b;\n"
                             b"long program_main(void) { return 17; }\n")
        built = self.build(source)
        self.assertEqual(built.returncode, 0, built.stderr.decode())
        evidence = Path(built.stdout.decode().strip())
        report = json.loads((evidence / "report.json").read_text())
        compiler = evidence / "CC"
        translated = subprocess.run([compiler, "32768", "4096"], input=source.read_bytes(),
                                    capture_output=True, timeout=10, check=True)
        self.assertEqual((evidence / "0.s").read_bytes(), translated.stdout)
        self.assertEqual((evidence / "0.cc.log").read_bytes(), translated.stderr)
        self.assertIn(b"source=168 assembly=", translated.stderr)
        role, instructions = translated.stdout.split(b"\n", 1)
        self.assertEqual(role, b".role program")
        adapted = (evidence / "0.elf.s").read_bytes()
        self.assertEqual(instructions.count(b".bss\n"), 2)
        self.assertEqual(adapted.count(b".bss\n.balign 8\n"), 1)
        self.assertEqual(adapted.replace(b".balign 8\n", b""),
                         instructions + b'.section .note.GNU-stack,"",@progbits\n')
        self.assertEqual(self.run_program(), (0, b"", b"", b"0000000000000011\n"))
        translation = report["translations"][0]
        self.assertEqual(translation, {
            "source": str(source), "input": "0.source", "compiler": "CC",
            "requirements": {"source_bytes": 168, "assembly_bytes": 186,
                             "workspace_bytes": 354, "peak_nodes": 2, "functions": 1},
        })
        for label, path in (("CC", compiler), ("0.source", source), ("image", self.exe)):
            contents = path.read_bytes()
            self.assertEqual(report["artifacts"][label],
                             {"bytes": len(contents), "sha256": hashlib.sha256(contents).hexdigest()})
        self.assertEqual(set(report["tools"]), {"clang", "as", "ld", "objcopy"})
        stages = {stage["stage"]: stage for stage in report["stages"]}
        self.assertEqual(stages["translate 0"]["argv"], [str(compiler), "32768", "4096"])
        self.assertEqual(stages["translate 0"]["returncode"], 0)
        self.assertEqual(stages["combine"]["argv"][1], "-r")
        self.assertEqual(stages["localize"]["argv"][1], "--keep-global-symbol=program_main")
        self.assertGreater(stages["translate 0"]["elapsed_ns"], 0)
        self.assertEqual(stages["publish"]["returncode"], 0)
        self.assertNotIn("report.json", report["artifacts"])


if __name__ == "__main__":
    unittest.main()
