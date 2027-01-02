"""Check admissions and stable evidence for the on-box compiler repeat.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
from copy import deepcopy
import json
from pathlib import Path
import shutil
from struct import pack
import tempfile
import unittest
from unittest.mock import patch

import compare_guest_repeat
import guest_repeat


HERE = Path(__file__).resolve().parent


def section(name, flags, size, raw, fixup=0):
    return pack("<8s8xIII4xH2xI", name, size, raw, fixup, bool(fixup), flags)


def object_bytes():
    """Build the independent three-section COFF fixture used by the ABI test."""
    call = bytes.fromhex("55 4889e5 e8 00000000 c9 c3")
    abi = bytes.fromhex("4d6567612d444f53010020000000648601010100000000000000000000000000")
    main = pack("<IIIhHBB", 0, 4, 0, 1, 0, 2, 0)
    name = pack("<I", 17) + b"program_main\0"
    return (pack("<HHIIIHH", 0x8664, 3, 0, 211, 2, 0, 0)
            + section(b".text", 0x60300020, 11, 140, 191)
            + section(b".rdata", 0x40400040, 8, 151, 201)
            + section(b".mdabi", 0x100800, 32, 159)
            + call + pack("<Q", 8) + abi
            + pack("<IIHIIH", 5, 1, 4, 0, 1, 1) + main
            + pack("<8sIhHBB", b"helper", 0, 0, 0, 2, 0) + name)


class SourceFrameChecks(unittest.TestCase):
    def test_exact_original_closure_is_framed_twice_identically(self):
        first, report = guest_repeat.compiler_source_frame(HERE)
        second, repeated = guest_repeat.compiler_source_frame(HERE)
        self.assertEqual(first, second)
        self.assertEqual(report, repeated)
        self.assertEqual([row["name"] for row in report["files"][:2]], ["guest.c", "cc.c"])
        self.assertEqual(len(report["files"]), 31)
        self.assertEqual((report["original_bytes"], report["framing_bytes"], len(first)),
                         (119354, 523, 119877))
        for row in report["files"][1:]:
            prefix = row["name"].encode() + b"\n"
            self.assertEqual(first[row["offset"]-len(prefix):row["offset"]], prefix)

    def test_separator_symlink_and_duplicate_manifest_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            clone = Path(folder) / "compiler"
            shutil.copytree(HERE, clone)
            original = (clone / "guest.c").read_bytes()
            (clone / "guest.c").write_bytes(original + b"\x1e")
            with self.assertRaisesRegex(ValueError, "separator"):
                guest_repeat.compiler_source_frame(clone)
            (clone / "guest.c").write_bytes(original)
            (clone / "cc.c").unlink()
            (clone / "cc.c").symlink_to(HERE / "cc.c")
            with self.assertRaisesRegex(ValueError, "invalid guest source"):
                guest_repeat.compiler_source_frame(clone)
            manifest = Path(folder) / "manifest"
            names = guest_repeat.guest_seed.MANIFEST.read_text().splitlines()
            manifest.write_text("\n".join(names[:-1] + [names[1]]) + "\n")
            with patch.object(guest_repeat.guest_seed, "MANIFEST", manifest), \
                    self.assertRaisesRegex(ValueError, "manifest"):
                guest_repeat.compiler_source_frame(HERE)


class AdmissionChecks(unittest.TestCase):
    def test_malformed_identity_is_a_value_error(self):
        for value in ({}, {"bytes": 1}, {"bytes": -1, "sha256": "a"*64},
                      {"bytes": 1, "sha256": "bad"}):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "identity"):
                guest_repeat.exact_id(value)

    def test_guest_tool_requires_clean_distinct_profile_and_provenance(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            image = folder / "COMPILER-AS.EXE"
            manifest_path = folder / "manifest.json"
            image.write_bytes(b"image")
            ident = guest_repeat.identity(b"image")
            manifest = {"experiment": "compiler-as", "target": "x86_64-q35",
                        "core": guest_repeat.WRITER_CORE, "buildchain": "revision",
                        "dirty": False, "source_sha256": guest_repeat.sha256(
                            (HERE.parent / "experiments/as/as.c").read_bytes()).hexdigest(),
                        "clang": "clang version", "lld": "LLD version",
                        "file": image.name, **ident, "profile": guest_repeat.AS_PROFILE,
                        "compile_definitions": guest_repeat.AS_DEFINITIONS}
            with patch.object(guest_repeat, "check_program"):
                manifest_path.write_text(json.dumps(manifest))
                guest_repeat.admit_guest_tool(
                    image, manifest_path, name="AS", source=HERE.parent / "experiments/as/as.c",
                    profile=guest_repeat.AS_PROFILE, definitions=guest_repeat.AS_DEFINITIONS,
                    buildchain_revision="revision")
                for field, bad in (("dirty", True), ("experiment", "as"), ("clang", ""),
                                   ("profile", {}), ("compile_definitions", [])):
                    changed = deepcopy(manifest)
                    changed[field] = bad
                    manifest_path.write_text(json.dumps(changed))
                    with self.subTest(field=field), self.assertRaisesRegex(ValueError, "seed"):
                        guest_repeat.admit_guest_tool(
                            image, manifest_path, name="AS",
                            source=HERE.parent / "experiments/as/as.c",
                            profile=guest_repeat.AS_PROFILE,
                            definitions=guest_repeat.AS_DEFINITIONS,
                            buildchain_revision="revision")

    def test_imported_compiler_report_and_current_closure_are_both_bound(self):
        frame, source = guest_repeat.compiler_source_frame(HERE)
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            image_path, report_path = folder / "ICC", folder / "report.json"
            image_path.write_bytes(b"image")
            image_id = guest_repeat.identity(b"image")
            linux_id = {"bytes": 1, "sha256": "b" * 64}
            report = {
                "action": "guest-seed", "status": "published", "output": str(image_path),
                "buildchain": {"revision": guest_repeat.IMPORTED_BUILDCHAIN, "dirty": []},
                "core": {"revision": guest_repeat.IMPORTED_CORE},
                "pe": {**image_id, "stack_bytes": guest_repeat.COMPILER_STACK},
                "artifacts": {"CC.EXE": image_id, "compiler.frame": guest_repeat.identity(frame)},
                "target": {"entry": "start", "adapter_entry": "program_main",
                           "compiler_entry": "stream_main", "stack_bytes": guest_repeat.COMPILER_STACK,
                           "stream_bindings": ["have_input", "have_output", "have_log",
                                               "read_byte", "write_byte", "write_log_byte"],
                           "runtime_inputs": ["start", "compiler", "stream"],
                           "runtime_libraries": [], "default_libraries": False},
                "linux_repeat": {"compiler": linux_id,
                                 "qualification": {"status": "passed", "translator": linux_id}},
                "source_manifest": source["manifest"],
                "translation": {"root": source["files"][0],
                                "headers": [{"name": row["name"], **row}
                                            for row in source["files"][1:]]}}
            with patch.object(guest_repeat, "check_program"):
                report_path.write_text(json.dumps(report))
                self.assertEqual(guest_repeat.admit_imported_cc(
                    image_path, report_path, HERE)[0], b"image")
                mutations = (
                    lambda row: row["target"].update(runtime_inputs="bad"),
                    lambda row: row["translation"]["headers"][0].update(sha256="0" * 64),
                    lambda row: row["buildchain"].update(revision="wrong"),
                    lambda row: row["pe"].update(stack_bytes=1))
                for mutate in mutations:
                    changed = deepcopy(report)
                    mutate(changed)
                    report_path.write_text(json.dumps(changed))
                    with self.subTest(changed=changed), self.assertRaises(ValueError):
                        guest_repeat.admit_imported_cc(image_path, report_path, HERE)


class TransportChecks(unittest.TestCase):
    def test_only_original_and_support_inputs_may_cross_com1(self):
        calls, ledger = [], []

        def upload(port, name, data):
            calls.append((port, name, data))
            return 1.25

        transport = guest_repeat.Transport("port", ledger, upload)
        transport.send("generation-2", "SRC2", b"original", "31 source files")
        self.assertEqual(calls, [("port", "SRC2", b"original")])
        self.assertEqual(ledger[0]["identity"], guest_repeat.identity(b"original"))
        with self.assertRaisesRegex(ValueError, "original/support"):
            transport.send("generation-2", "G2S", b"generated", "assembly")
        self.assertEqual(len(calls), 1)


class StackChecks(unittest.TestCase):
    @staticmethod
    def assembly(extra=b""):
        calls = {
            b"stream_main": [b"expression", b"lower", b"statement", b"have_input",
                             b"have_output", b"have_log", b"read_byte", b"write_byte",
                             b"write_log_byte"],
            b"expression": [b"atom"], b"atom": [b"member"], b"member": [b"expression"],
            b"lower": [b"member_address"], b"member_address": [b"lower"],
            b"statement": [b"conditional"], b"conditional": [b"loop_statement"],
            b"loop_statement": [b"statement"]}
        result = bytearray(b".role program\n")
        for name, targets in calls.items():
            result.extend(name + b":\n pushq %rbp\n movq %rsp, %rbp\n subq $16, %rsp\n")
            result.extend(b"".join(b" call " + target + b"\n" for target in targets))
            result.extend(b" leave\n retq\n")
        return bytes(result) + extra

    def test_full_compiler_has_only_the_three_source_bounded_cycles(self):
        result = guest_repeat.compiler_stack_evidence(self.assembly())
        self.assertEqual(result["functions"], 9)
        self.assertLess(result["static_bound_bytes"], result["stack_reserve_bytes"])
        self.assertEqual(result["source_limits"], {
            "expression_depth": 24, "lower_depth": 24, "scope_control_depth": 16})
        # Three 32-byte frames are charged on all 25 guarded activations.
        self.assertEqual(result["scc_frame_charges"]["expression"], 3 * 32 * 25)
        self.assertEqual(result["scc_frame_charges"]["statement"], 3 * 32 * 33)

    def test_changed_cycle_and_missing_prologues_need_review(self):
        changed = self.assembly(b"helper:\n pushq %rbp\n movq %rsp, %rbp\n"
                                b" subq $16, %rsp\n call helper\n leave\n retq\n")
        with self.assertRaisesRegex(ValueError, "recursion graph"):
            guest_repeat.compiler_stack_evidence(changed)
        with self.assertRaisesRegex(ValueError, "fixed frames"):
            guest_repeat.compiler_stack_evidence(b"stream_main:\n retq\n")


class ObjectChecks(unittest.TestCase):
    def test_role_abi_checker_accepts_general_program_objects(self):
        obj = object_bytes()
        self.assertEqual(guest_repeat.check_program_object(obj, "unit")["sections"], 3)
        damaged = obj.replace(guest_repeat.PROGRAM_ABI, b"X" * len(guest_repeat.PROGRAM_ABI))
        with self.assertRaisesRegex(RuntimeError, "program ABI"):
            guest_repeat.check_program_object(damaged, "unit")


class StableComparisonChecks(unittest.TestCase):
    @staticmethod
    def report(profile):
        product = {"bytes": 1, "sha256": "a" * 64}
        command = {"reservation_peak_frames": 7}
        generation = {
            "translator": {"name": "ICC"}, "capacities": {},
            "products": {"image": product}, "member_bytes": [1, 2],
            "object_inventory": {"compiler": product, "stream": product},
            "pe": product, "static_stack": product,
            "collection": {"command": "objects", "reply": "OK", "elapsed_ms": 1},
            "runs": {"cc": command, "compiler_as": command,
                     "stream_as": command, "ld": command}}
        program = {"answer": 37, "products": {"image": product}, "pe": product,
                   "object_inventory": product}
        guest = {
            "uploads": [{"phase": "seeds", "name": "ICC", "origin": "#43",
                         "identity": product, "upload_ms": 1}],
            "generations": {"generation-1": generation, "generation-2": generation},
            "removals": [{"removed": "ICC"}], "comparison": {"equal": True},
            "qualification": {"program_37": program, "program_38": program,
                              "frame_edit": {"offset": 1},
                              "short_output": {"frame": product, "prefix": product,
                                               "diagnostic": product,
                                               "diagnostic_text": "output full",
                                               "run": {"command": "run CC2", "reply": "error",
                                                       "reservation_peak_frames": 7,
                                                       "elapsed_ms": 1}},
                              "retry_38": program, "retry_equal": {"image": product},
                              "retained": {"CC2": product}},
            "peak_buffer_bytes": 10, "peak_slots": 8, "final": {"owned": 0}}
        return {"outcome": "passed", "engine_profile": profile,
                "buildchain": {"observer_revision": "b"}, "core": {"revision": "c"},
                "source": product, "seeds": {"ICC": product, "AS": product, "LD": product,
                                               "guest_stream": product},
                "guest_results": guest}

    def test_qemu_comparison_rejects_any_stable_product_mutation(self):
        with tempfile.TemporaryDirectory() as folder:
            paths = [Path(folder) / name for name in ("q10.json", "q11.json")]
            reports = [self.report(profile) for profile in ("qemu10", "qemu11")]
            reports[1]["guest_results"]["qualification"]["short_output"][
                "run"]["elapsed_ms"] = 999
            for path, report in zip(paths, reports):
                path.write_text(json.dumps(report))
            self.assertEqual(compare_guest_repeat.compare(*paths)["engine_profiles"],
                             ["qemu10", "qemu11"])
            mutations = (
                lambda row: row["guest_results"]["qualification"]["short_output"][
                    "prefix"].update(sha256="0" * 64),
                lambda row: row["guest_results"]["uploads"][0]["identity"].update(
                    sha256="1" * 64),
                lambda row: row["guest_results"]["removals"][0].update(
                    refusal="different"),
                lambda row: row["guest_results"]["generations"]["generation-2"][
                    "products"]["image"].update(sha256="2" * 64))
            for mutate in mutations:
                changed = deepcopy(reports[1])
                mutate(changed)
                paths[1].write_text(json.dumps(changed))
                with self.assertRaisesRegex(ValueError, "differ"):
                    compare_guest_repeat.compare(*paths)


if __name__ == "__main__":
    unittest.main(verbosity=2)
