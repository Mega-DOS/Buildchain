# Compile and run FILTER on Q35

*Co-authored by Mega-DOS contributors and OpenAI Codex. Stream ABI
review and RBX control by OpenAI Codex (native_review_r9).*

[FILTER](https://github.com/Mega-DOS/Buildchain/issues/25) adds one to
each input byte modulo 256. Input `00 0D FF` gives `01 0E 00`. Change
only [transform.c](transform.c) to add two and the same input gives
`02 0F 01`. Each version of the helper links to the original
[caller](filter.c). Both files start with the ordinary program request.

## What the caller needs

- The five function declarations use existing integer signatures.
  `have_input` and `have_output` check the grants before any transfer.
  A missing grant returns 1.
- `read_byte` returns a signed long. A braced `while` uses signed
  less-than to distinguish bytes from EOF (−1) and read error (−2).
  A premature conversion to a byte would turn EOF into data.
- `pair[0]` holds the input and `pair[1]` the result. The caller stores
  only after reading a byte. [The typed IR](ir.md#follow-the-filter-call)
  records both indices, the unsigned byte call, the widening for
  `write_byte` and each physical source offset.
- In the helper, integer promotion makes the sum an `int`. Converting
  the result to `unsigned char` keeps the low eight bits. A nonzero
  write status immediately returns 2. A read error also returns 2.
  Only EOF after successful writes returns 0. No terminator, decoding
  or newline translation participates.

Local declarations at function scope start with `long` or `unsigned`.
Scalars require an initializer. Arrays require `unsigned char`, a positive
decimal extent and constant decimal indices. Each element occupies one
private eight-byte slot. The eight slots include the optional parameter.
There is no address-taking or array decay. Stores target declared locals.
The compiler accepts `if (test) return value;`, non-nested
`while (test) { ... }` and a required final return. A loop body contains
stores and guarded returns. Reads require a preceding store on every
continuing path. Less-than yields `int` after the usual arithmetic
conversions. Signed operands use `setl`, unsigned operands use `setb`.

## Reproduce

Use the [compiler setup](README.md#reproduce-the-checks) with running Core
`f9755de09f18655290646b8d1c50afc760c83ead` for this proof. It supplies
the private [objects command](https://github.com/Mega-DOS/Core/blob/f9755de09f18655290646b8d1c50afc760c83ead/monitor/docs/operator.md#collect-guest-objects-for-ld).
Keep the Core writer at `ac82d547e7a8ab3bd1ab0c38ef29e6761cb0c3ab`
and the reviewed seed checkout at `9ab82c03c4db6270562156b416c1a30329f31939`.
Use a clean compiler checkout for qualification. Build its ordinary AS
and LD before running the [observer](filter_q35.py). The observer checks
both manifests, tool bytes, source digests, writer and revision. It records
the compiler source identity and both working tree states.

```sh
make -C ../Core build tui
make -C ../Buildchain-reviewed stream-compiler assembler linker MD_CORE=../Core-cc65
make assembler linker MD_CORE=../Core-cc65
make test-compiler MD_CORE=../Core-cc65
make test-host MD_CORE=../Core-cc65
python3 -B compiler/test_charmap.py --core ../Core
PYTHONPATH=../Core python3 -Bu compiler/filter_q35.py --buildchain ../Buildchain-reviewed
PYTHONPATH=../Core python3 -Bu compiler/filter_q35.py --buildchain ../Buildchain-reviewed \
    --engine-profile qemu11 --qemu /opt/homebrew/Cellar/qemu/11.2.0/bin/qemu-system-x86_64 \
    --resources /Applications/UTM.app/Contents/Resources/qemu
```

Run the separate `toolchain` and `compiler-q35` controls on both engines
as described in the compiler setup. The latter includes reference links
for the call and CHARMAP checks. The [host tests](filter_host.py) run the
two sources with Clang and [instrumented streams](check_filter.c), count
reads and writes, inject read errors and compare against an independent
byte calculation. Host builds of CC, AS and LD separately check all six
input orders for each increment. None supplies a program to the guest.

## Keep grants private to the invocation

An ordinary System V AMD64 caller may save RBX, use it across calls and
restore it before returning. The [single-unit seed](../experiments/ccstream/cc.c)
uses RBX internally for its stream table. An ordinary exported function
cannot assume that its caller leaves that address in RBX. For example,
Clang can keep a prospective exit value in EBX across `have_output`.

The [ordinary entry](stream.s) reserves 40 stack bytes. It validates the
launch record and stages three handles in the first 24 bytes. Only after
all checks pass does it publish the three words to local, RIP-relative
`.bss` slots. Each helper computes its own slot address. The entry clears
all three slots on return, including invalid launches, preserving RAX.
Each launch has a private image with one active entry. This arrangement
does not cover concurrent or recursive entry into the same image.

The four exports take no arguments except for the byte in RDI on
`write_byte`. They return a handle or status in RAX, may clobber RCX,
RDX, R8 and flags, and leave all callee-saved registers alone. The log
helpers and all three slots have no external definitions.

[Host checks](stream_checks.py) compare the entry to Stage 0 with just
the frame, publication, cleanup and lookup changes enumerated. They
repeat the original 64-byte caller with a saved RBX and one extra
`movq %rsp, %rbx` around `have_output`. The existing stack-only model
uses an extra 32 bytes for surrogate data addresses. Poisoning and
checking those words exercises cleanup through success and refusal.
The model also covers shuffled grants, malformed launch records and
transfer errors. Object inspection and both guests use the original
assembly with real RIP-relative addresses.

## Inspect one guest boot

Each boot first builds the reviewed COPY control and copies all 256
byte values. Stage 0 builds the [host-preprocessed production CC](README.md#assemble-the-compiler-source)
as NATIVE. Remove all three seed tools, check that CC can no longer run,
then load the ordinary AS and LD. Keep the entry object in `S.O` for
the C links and the separate ABI probe.

The following commands show the data flow with buffer setup omitted.
The [observer](filter_q35.py) captures and checks every serial write in
each build window against the exact commands and source or data frames.
It reads back the resulting products only after running the program.

```text
run AS S.S S.O LOG
run NATIVE A.C A.S A.CL
run AS A.S A.O LOG
run NATIVE H.C H.S H.CL
run AS H.S H.O LOG
objects PACK S.O A.O H.O
run LD PACK GOOD LOG
run GOOD IN OUT
```

Compare `GOOD.tx`, `PROBE.tx`, `EDIT.tx`, `RETRY.tx`, the four counted streams,
C sources, assembly, diagnostics, objects, programs and outputs across
engines. Check the recorded `commands`, `units`, `links` and `windows` in
each fresh `report.json`. Keep the reports private.

| Unit | Input bytes | Assembly bytes | Object bytes | Peak IR rows |
| --- | ---: | ---: | ---: | ---: |
| Raw entry | 3,640 | 3,640 | 1,383 | — |
| Caller | 597 | 1,487 | 692 | 46 |
| Either helper | 174 | 332 | 220 | 5 |
| Independent ABI probe | 1,302 | 1,302 | 650 | — |

[Independent expectations](filter_proof.py) cover the complete AMD64 COFF
records, including the ordinary role, symbols, code and relocations.
The FILTER stream is 2,315 bytes. The 2,560-byte PE places the helper,
caller and entry at offsets 12, 68 and 392 in the executable read-only
text section. The caller's zero-addend REL32 at offset 195 resolves to
12 − (68 + 195 + 4) = −255. Across the edit the only changed bytes are
helper source 169, assembly 218, object 133 and PE 1,069, counting from zero.
The 808-byte entry has one REL32 to `stream_main` and twelve REL32 sites
to the three local words. The 1,200-byte text starts at RVA 4,096 and
file offset 1,024. The 24-byte writable, non-executable `.bss` starts
at RVA 8,192 and occupies zero file bytes.

Immediately after GOOD, assemble [stream_probe.s](stream_probe.s) and
collect `P.O S.O` into a 2,049-byte stream. The probe holds a pointer to
two zero words in RBX across calls to all four exports. It checks RBX
after every call and both words before returning. It rejects a byte
value of 256 and echoes the three input bytes until EOF. Missing input
must make `read_byte` return −2 and missing output must make `write_byte`
return 1. A short write must return 2. A full retry with a separate log
grant must leave that log empty. Exit 3 indicates a failed assertion.
The probe stack bound is 88 bytes including the entry and raw stub.

The maximum user call path occupies 160 bytes. The entry takes 48,
the caller 80 and the helper 32, including return addresses and saved
registers. The raw byte stubs take eight in place of the helper. RSP
remains 16-byte aligned at each call. The expected instructions use no
red zone. This is a static bound for FILTER. The separate [compiler
stack trace](README.md#measure-the-compiler-stack) checks a 4,032-byte
bound in NATIVE. The [current compiler image](ir.md#cost) requires
39 frames. The original FILTER measurements used 29 frames for NATIVE,
248 for ordinary AS, 140 for ordinary LD and eight each for FILTER and
the probe. The private zero-filled page costs one frame. Named buffers
peaked at 671,744 bytes during bootstrap and 184,320 during those trials.

Run both programs on empty input, all 256 values and a 4,099-byte input
ending with the sample. Check missing grants and a one-byte-short output.
The first 4,098 transformed bytes survive in the incomplete destination.
The monitor refuses reuse of that destination. Verify the original input
and prior complete output after a fresh full-sized retry. Eleven invalid
translations check physical byte offsets including comments and CRLF.
Failed assemblies stay incomplete and AS must refuse them. Rebuild the
first helper and reverse the object order. Check the retained originals,
the two earlier programs, the recovered bytes, frame balances after
each run and the final empty inventory. The proof uses explicit monitor
buffers. File persistence and the workstation demonstration are separate.
