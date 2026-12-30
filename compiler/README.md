# Build the first native C23 compiler on Mega-DOS

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

[Buildchain #21](https://github.com/Mega-DOS/Buildchain/issues/21) starts the
[production compiler](https://github.com/Mega-DOS/Buildchain/issues/20).
The existing [Stage 0 compiler](../experiments/ccstream/README.md) can compile
the complete [new compiler source](cc.c) in one pass. After that build we
remove Stage 0 CC. The new compiler translates 83 independent programs and
the existing AS and LD turn each one into a runnable image. Eleven more
callers use native AS and a separate [reference link](#call-an-external-helper)
to test [Buildchain #23](https://github.com/Mega-DOS/Buildchain/issues/23).

## What the last program proves

In [witness.c](witness.c) the expression `1 ? -1 : x` always chooses −1.
The other arm still matters. With unsigned `x` the conditional has type
unsigned int, so its value becomes 4,294,967,295. Returning it as a signed
64-bit long preserves that positive value. The two additions in
`1 + bump(widen(0))` give **4,294,967,297**. Reading only the low 32 bits
would give 1 and hide a sign error.

[boundary.c](boundary.c) multiplies an unsigned long by a long to leave only
bit 63 set. The true branch passes 66,047 through an unsigned short parameter
and through an unsigned char return. It combines 511 and 255 into **511,255**.

The [arithmetic table](cases.py) independently specifies the sum type and
expected value for nine types in both operand positions. Each of the 81
programs calls two functions. [Host tests](test_compiler.py) check Clang's
C23 `_Generic` selection, its optimized return value, the new compiler's
reported expression type and the result of interpreting its assembly.
[Q35](q35.py) executes the actual linked AMD64 instructions for all 83
programs. Clang supplies no input to the guest translation.

## Call an external helper

~~~c
extern unsigned reference(int);
long program_main(void) { return 4294967295 + reference(-2147483648); }
~~~

The caller keeps a 64-bit left operand live across the call. The independent
[assembly helper](reference.S) checks the argument in RDI, overwrites
volatile registers and returns 0x1FFFFFFFF in RAX. The caller must keep
only the unsigned low 32 bits. Expect **8,589,934,590** on the monitor,
including on a second run after the refusal tests.

The [cases](external.py) cover signed and unsigned 8-, 16-, 32- and
64-bit values, plain char, bool and a no-argument prototype. Each source
uses one external call. Host Clang checks the C conversions independently.
On Q35, NATIVE compiles the caller and AS reads its original assembly
buffer. The [observer](q35_calls.py) checks source-call evidence and
reconstructs the COFF headers, ABI 0 marker, symbols and relocation around
the emitted code. It requires one near call with a zero displacement and
an AMD64 REL32 naming the undefined external symbol `reference`.

Host Clang assembles the reference helper and entry stub. Host LLD links
that object to an unchanged export of the guest caller object. Core's
image writer wraps the single fixed code section for upload. The guest
runs the resulting program. This isolates the compiler from the
[native multi-object linker](https://github.com/Mega-DOS/Buildchain/issues/24)
and still requires host assistance.

The callee checks 16-byte alignment and measures 48 stack bytes from
entry, including both return addresses and saved frame pointers. Core's
fixed-frame checker verifies the same depth and rejects red-zone slots.
The entry stub checks RBX, RBP, R12–R15, RSP and the direction flag on
return. The RDI comparison checks the compiler's own full-width extension
of narrow arguments. The callee deliberately leaves unrelated high bits
in narrow results.

## Reproduce the checks

Start in Buildchain. Follow [the host prerequisites](../README.md#build-the-first-experiment)
to prepare the clean Core writer at `ac82d547e7a8ab3bd1ab0c38ef29e6761cb0c3ab`.

```sh
make test-compiler MD_CORE=../Core-cc65
make test-host MD_CORE=../Core-cc65
```

For the native run use two additional checkouts. The running Core owns
the monitor and observer. The earlier Buildchain owns the three seed tools.
Keep this compiler checkout separate from both. Skip the clone commands
if the matching directories already exist.

```sh
git clone --no-checkout https://github.com/Mega-DOS/Core.git ../Core
git -C ../Core switch --detach c7e43a5206a922698071ecff780c6c895339b617
git clone --no-checkout https://github.com/Mega-DOS/Buildchain.git ../Buildchain-reviewed
git -C ../Buildchain-reviewed switch --detach 9ab82c03c4db6270562156b416c1a30329f31939
```

[Set up QEMU and the pinned firmware in the running Core checkout](https://github.com/Mega-DOS/Core/blob/c7e43a5206a922698071ecff780c6c895339b617/docs/test/toolchain.md#run-the-qualification).
Use its Apple seed profile with Apple Clang 21.0.0, Zig 0.14.1's LLD 19.1.7
and QEMU 10.0.12. Put Zig on PATH. If using Core's Python installation of
Zig, run `export PATH="$PWD/../Core/.build/tools/ziglang:$PATH"`.

```sh
make -C ../Core build
make -C ../Buildchain-reviewed stream-compiler assembler linker MD_CORE=../Core-cc65
make -C ../Core test-host
make -C ../Core toolchain BUILDCHAIN=../Buildchain-reviewed
make compiler-q35 CORE=../Core STAGE0=../Buildchain-reviewed
```

Repeat the two guest commands with the
[QEMU 11.2.0 profile](https://github.com/Mega-DOS/Core/blob/c7e43a5206a922698071ecff780c6c895339b617/docs/test/toolchain.md#select-the-emulator).
Pass the same engine arguments in `TOOLCHAIN_ARGS` for the three-boot
control and `COMPILER_ARGS` for the compiler run. Compare the `unit.s`,
`unit.obj` and `unit.exe` files and the recorded results across engines.

The observer prints its private evidence directory. Set
`COMPILER_ARGS="--evidence-root=/path/to/private/directory"` to move it.
Check `outcome`, both working tree flags and the source identities in
`report.json`. The field `buildchain` names the seed revision and
`compiler_revision` names the source under test. The monitor accepts source
bytes and complete seeds. The reference link above uses the exported
caller object. A separate pressure test uploads two copies of the guest
compiler with different PE stack requests. See `external_calls`,
`external_boundaries` and `compiler_stack` in the compiler report.
The observer requires a refusal when it tries to run the removed CC. Only
the final executable remains in the buffer inventory for the last run.

## Follow a translation

1. `stream_main` reads counted bytes. `next` recognizes a token at its
   physical byte offset, skipping whitespace and both C comment forms.
   A name refers to the original source for the lifetime of the translation.
2. `function` records the signature. `expression` builds typed nodes.
   `promote`, `common` and `convert` determine conversions before lowering,
   including conversions on both conditional arms, arguments and returns.
   For these LP64 ranks a wider signed type represents every value of a
   narrower unsigned type. Types of the same width and different rank
   will need an explicit rank and range rule when long long arrives.
3. `generate` records source calls, result and argument ABI classes,
   frame size and helper count in the diagnostic stream. `lower` emits
   symbolic System V AMD64 assembly. Each pending operand has a fixed slot.
   Saving RBP after the return address aligns RSP. The allocation is a
   multiple of 16 bytes and no function uses the red zone.
4. The next function reuses the IR slots. The driver keeps the assembly
   private until the translation succeeds. A later delivery failure leaves
   an incomplete monitor buffer. The [experimental ABI marker](../experiments/as/README.md)
   comes from the existing assembler.

| Resource | Current bound |
| --- | ---: |
| Source and assembly | 8,192 and 32,768 bytes |
| Diagnostic and evidence stream staging | 4,096 bytes |
| Identifier | 31 bytes |
| Decimal literal magnitude | 4,294,967,295 |
| Distinct function signatures, including the entry | 31 |
| IR per function | 127 nodes |
| Nested expression and lowering calls | 24 each |

There is no heap. The log records input and output bytes and the largest
IR used by one function. The guest report records per-command timings,
reserved frames, buffer use, PE stack requests, static call depth in bytes
for the programs and final recovery. The [compiler stack check](#measure-the-compiler-stack)
also reads RSP independently during two translations.

The paired [limit tests](external.py) fill source, assembly, signature and
IR storage, then exceed each by one. Nested calls reach the parser's
24-level limit. A return conversion exercises the separate lowering
limit. Both run in the guest with a 16 KiB compiler stack. A failed
translation leaves no assembly bytes. The monitor must refuse to save
or assemble that incomplete buffer and must retain the last successful
assembly and executable unchanged.

The host checks malformed source, read faults, missing grants, exhaustion
and retry. Q35 interrupts the new compiler, then tests a missing log,
a short assembly destination and a short diagnostic destination. It
requires AS to refuse the incomplete buffers, checks the original input and
last good assembly, then compares a retry byte for byte.

## Measure the compiler stack

The 48-byte measurement above belongs to the generated caller and its
reference helper. **NATIVE itself reaches 3,872 bytes** on the deep input
below. Its normal executable reserves and commits 16 KiB.

### Count the frames

[The host check](compiler_stack.py) reads the actual assembly emitted by
Stage 0 CC. It counts eight bytes for each return address, eight for each
saved frame pointer and the fixed allocation in each prologue. The stream
entry saves RBX and allocates 32 bytes. Its stream stubs need only a return
address. Interrupt handlers run on a separate kernel stack.

The proof is specific to this ordinary compiler. Both `expression` and
`lower` increment the shared depth before descending and decrement it
before returning. Parsing finishes before lowering begins. At depth 24 the
next activation can call `fail` or return immediately. Its own frame still
counts. The checker follows direct calls, taking the deepest child at each
step and accounting for that final refusal path.

| Deepest successful path | Bytes |
| --- | ---: |
| Entry, `stream_main`, `translate`, `function` | 48 + 48 + 32 + 96 |
| 24 pairs of `expression` and `atom` | 24 × (80 + 64) |
| `lookup`, `same`, `span` and a character test | 48 + 64 + 48 + 32 |
| **Total** | **3,872** |

The host accepts this byte budget and refuses 3,871. A separate synthetic
caller and leaf fit exactly 16,384 bytes and exceed the budget at 16,400.
Both cases run in `make test-compiler`. On Q35, Core's independent fixed-frame
checker also rejects a slot one byte below the allocation. The stack check
pins the compiler assembly and executable digests. When either changes,
review the frame rules, depth guards, runtime and trace addresses before
updating the expected identities.

### Observe the guest

[The Q35 observer](q35_stack.py) enables QEMU CPU logging without block
chaining for just two runs of the original NATIVE. It restricts the log to
the compiler's code. Starting with `long f(void);`, the entry returns
`f()` wrapped in 23 pairs of parentheses. The first `expression` receives
control 232 bytes below the initial stack top. Each nested call arrives
another 144 bytes lower. The 24th reaches the identifier comparison.
One more pair of parentheses produces `byte 68 - nesting limit` and no
usable assembly. That run reaches 3,840 bytes. It refuses the input before
the deepest name lookup.

Read `compiler.trace` at the offsets and lengths recorded under
`compiler_stack.fit` and `compiler_stack.over`. The observer checks the
entry and exit RSP, user privilege, bounds and successive call depths. It
reports the lowest RSP seen at translation-block boundaries. The successful
case reaches the independently computed upper bound. Sampling alone gives
only a lower bound. Trace lengths and sample counts can vary by run.

### Refuse one page short

Two temporary copies of the same 25,088-byte compiler differ from the
original only in the stack reserve and commit fields. A 4 KiB stack leaves
224 bytes beyond the measured maximum. This compiler needs 23 frames
including the image, launch record, stack and leaf table. An 8 KiB request
needs 24. The normal 16 KiB request needs 26.

Suspend the smaller compiler, hold the remaining physical frames and abort
it to return exactly 23 frames. The monitor must refuse the 24-frame launch
without changing buffer or frame ownership. The 23-frame launch then uses
the same input and destinations successfully. Release the held frames and
retry both the refused compiler and the original NATIVE. Require identical
assembly and diagnostics, unchanged input and saved output, and a second
successful execution of the earlier external-call program. The monitor's
boot-wide frame peak includes deliberate pressure. Use the per-launch
figures in `compiler_stack.pressure` for compiler costs.

## Implementation gaps

This is the first working path toward [C23](https://github.com/Mega-DOS/Design/blob/main/docs/adr/0002-restricted-c.md).
It handles ASCII input, decimal integers with optional unsigned suffix,
`true`, `false`, parentheses, unary minus, addition, subtraction,
multiplication, conditional expressions and calls to earlier helpers.
An external prototype accepts `void` or one integer parameter, optionally
named. The `extern` keyword is optional. Compatible declarations share a
signature. AS receives one `.extern` per referenced helper. A conflicting
declaration points to the later name. A missing or extra argument points
to the closing parenthesis, extra comma or unexpected first argument.
A function has a single return statement, either a void parameter list or
one named integer parameter, and an integer result. The entry is
`long program_main(void)`. Other definitions require `static`.

Everything outside those forms remains implementation work. In particular,
object pointers, more integer ranks and literal forms, shifts, division,
remainder, comparisons, bitwise and logical operations, assignments,
general declarations, more arguments, control flow, preprocessing,
aggregates, floating point and compiling an exported helper definition
remain open.
Diagnostics currently identify the first error by zero-based physical byte
offset. Broader diagnostic coverage and the later self-build milestones remain
open. The stack checks cover this Stage 0 build and the named inputs.
Future compiler builds need their own accounting.
