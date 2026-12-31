"""Host controls for the ordinary stream entry. See filter.md.

Mega-DOS contributors and OpenAI Codex, including native_review_r9.
MIT, see LICENSE.
"""
from itertools import permutations
from struct import pack_into

from ld.direct import counted
from model import GRANTS, INPUT, LOG, OUTPUT, launch, run
import filter_proof as proof


def ordinary_entry(seed):
    """Account for every difference from the unmodified single-unit runtime."""
    marker = b".globl program_main\n"
    entry = seed[seed.index(marker):].decode()
    entry = entry.replace(" pushq %rbx\n subq $32, %rsp\n movq %rsp, %rbx\n",
                          " subq $40, %rsp\n")
    publish, clear, bss = "", " movq $0, %rdx\n", ".bss\n"
    for slot, offset in proof.SLOTS:
        disp = offset or ""
        address = f" leaq {slot}(%rip), "
        publish += address + f"%rcx\n movq {disp}(%rsp), %rax\n movq %rax, (%rcx)\n"
        clear += address + "%rcx\n movq %rdx, (%rcx)\n"
        bss += slot + ":\n.zero 8\n"
        for reg in ("%rax", "%rcx"):
            entry = entry.replace(f" movq {disp}(%rbx), {reg}\n",
                                  address + f"{reg}\n movq ({reg}), {reg}\n")
    entry = entry.replace(" call stream_main\n", publish + " call stream_main\n")
    entry = entry.replace(" addq $32, %rsp\n popq %rbx\n", clear + " addq $40, %rsp\n")
    return (entry+bss).encode()


def modeled_entry():
    """Give the existing stack-only interpreter an isolated 24-byte data region.

    The model's entry RSP is 0x8000-8. Reserve an extra 32 bytes above
    the unmodified 40-byte frame and map each LEA to its model address.
    Poison those words and check teardown even for an invalid launch.
    The guest executes the original assembly with a real .bss section.
    """
    code, _ = proof.RUNTIME.decode().split(".bss\n")
    allocate = " subq $72, %rsp\n movq $99, %rax\n"
    verify = ""
    for slot, offset in proof.SLOTS:
        disp = 48+offset
        addr = 0x8000 - 8 - 72 + disp
        code = code.replace(f" leaq {slot}(%rip), ", f" movq ${addr}, ")
        allocate += f" movq %rax, {disp}(%rsp)\n"
        verify += f" movq {disp}(%rsp), %rcx\n testq %rcx, %rcx\n jne .Lleaked\n"
    code = code.replace(" subq $40, %rsp\n", allocate)
    return code.replace(" addq $40, %rsp\n", verify + " jmp .Lchecked\n.Lleaked:\n"
                        " movq $99, %rax\n.Lchecked:\n addq $72, %rsp\n").encode()


def rbx_caller(assembly, reuse):
    """Reproduce the reviewer's valid register allocation in the 64-byte frame."""
    call = b" call have_output\n"
    if assembly.count(call) != 1 or b"-40(" in assembly or b"%rbx" in assembly:
        raise ValueError("Unexpected caller frame")
    save = b" movq %rbx, -40(%rbp)\n movq $0, %rax\n movq %rax, 8(%rsp)\n"
    local = b" movq %rsp, %rbx\n" if reuse else b""
    return assembly.replace(call, save + local + call + b" movq -40(%rbp), %rbx\n")


class StreamChecks:
    def test_ordinary_entry_and_valid_rbx_reuse(self):
        seed, _ = self.invoke("cc", self.source.read_bytes(), 448*1024)
        self.assertEqual(proof.RUNTIME[proof.RUNTIME.index(b".globl program_main\n"):],
                         ordinary_entry(seed))
        self.assertNotIn(b"%rbx", proof.RUNTIME)
        caller, _ = self.invoke("bootstrap", proof.CALLER, 32768)
        helper, _ = self.invoke("bootstrap", proof.HELPER, 32768)
        s, _ = self.invoke("as", proof.RUNTIME, 2048)
        h, _ = self.invoke("as", helper, 2048)
        for reuse in (False, True):
            text = rbx_caller(caller, reuse)
            a, _ = self.invoke("as", text, 2048)
            image, _ = self.invoke("ld", counted(s, a, h), 4096)
            self.assertEqual(len(image), 2560)
            trace = []
            self.assertEqual(run(modeled_entry()+text+helper, proof.SAMPLE, call_trace=trace),
                             (0, b"\x01\x0e\x00", b""))
            self.assertEqual(trace.count(("transform", 0)), 3)

    def test_all_exports_with_caller_owned_rbx(self):
        s, _ = self.invoke("as", proof.RUNTIME, 2048)
        p, _ = self.invoke("as", proof.PROBE, 2048)
        for order in ((s, p), (p, s)):
            image, _ = self.invoke("ld", counted(*order), 4096)
            self.assertEqual(image, proof.probe_image(s, p))
        probe = modeled_entry() + proof.PROBE
        for order in permutations(GRANTS):
            trace = []
            self.assertEqual(run(probe, proof.SAMPLE, record=launch(order), call_trace=trace),
                             (0, proof.SAMPLE, b""))
            self.assertEqual(trace, [(name, 0) for name in
                             ["stream_main", "have_input", "have_output", "write_byte",
                              *(["read_byte", "write_byte"] * 3), "read_byte"]])
        self.assertEqual(run(probe, proof.SAMPLE, capacity=2), (2, proof.SAMPLE[:2], b""))
        for grants in ((), GRANTS[:2], (GRANTS[0], GRANTS[2])):
            self.assertEqual(run(probe, proof.SAMPLE, record=launch(grants)), (1, b"", b""))
        self.assertEqual(run(probe, proof.SAMPLE, record=launch(GRANTS[1:])),
                         (0, proof.SAMPLE, b""))

    def test_reject_changed_grant_storage_and_fixups(self):
        s, _ = self.invoke("as", proof.RUNTIME, 2048)
        # BSS extent, raw file pointer, permissions, first slot reference,
        # and the section and binding of the first local definition.
        for offset in (76, 80, 99, 980+4, 1110+6*18+12, 1110+6*18+16):
            wrong = bytearray(s)
            wrong[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                proof.check_object("S", wrong)

    def test_invalid_launch_never_reaches_caller(self):
        probe = modeled_entry() + proof.PROBE
        bad = [b"", launch()[:47], launch()[:95],
               launch((*GRANTS[:2], (3, OUTPUT, 2, 0x80100))),
               launch((*GRANTS[:2], (2, LOG, 2, 0x80100)))]
        for offset, value in ((0, 0), (4, 1), (8, 95), (12, 1), (32, 4), (32, 2),
                              (36, 1), (40, 1), (44, 1), (48, 0), (52, 0), (56, 1),
                              (60, 0), (72, 2), (76, 0), (88, 1), (92, 0)):
            record = bytearray(launch())
            pack_into("<I", record, offset, value)
            bad.append(record)
        for record in bad:
            trace = []
            self.assertEqual(run(probe, proof.SAMPLE, record=record, call_trace=trace),
                             (1, b"", b""))
            self.assertEqual(trace, [])

    def test_transfer_status_and_grant_separation(self):
        # Internal log helpers share the original launch checks. Only the
        # four ordinary exports are visible to separately assembled callers.
        body = (b"stream_main:\n subq $8, %rsp\n call have_log\n testq %rax, %rax\n"
                b" je .Lout\n movq $65, %rdi\n call write_log_byte\n"
                b".Lout:\n addq $8, %rsp\n retq\n")
        self.assertEqual(run(modeled_entry()+body), (0, b"", b"A"))
        self.assertEqual(run(modeled_entry()+body, record=launch(GRANTS[1:])), (0, b"", b""))
        caller, _ = self.invoke("bootstrap", proof.CALLER, 32768)
        helper, _ = self.invoke("bootstrap", proof.HELPER, 32768)
        code = modeled_entry()+rbx_caller(caller, True)+helper
        for handle in (INPUT, OUTPUT):
            for pair in ((0, 0), (0, 2), (1, 0), (3, 1), (2, 1)):
                self.assertEqual(run(code, proof.SAMPLE, fault=(handle, *pair)), (2, b"", b""))
        self.assertEqual(run(code, proof.SAMPLE), (0, proof.answer(proof.SAMPLE, 1), b""))
