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
git -C ../Core switch --detach 320aecfa4f19ea7800802e09d4773dbf23ee513f
git clone --no-checkout https://github.com/Mega-DOS/Buildchain.git ../Buildchain-reviewed
git -C ../Buildchain-reviewed switch --detach 9ab82c03c4db6270562156b416c1a30329f31939
```

[Set up QEMU and the pinned firmware in the running Core checkout](https://github.com/Mega-DOS/Core/blob/320aecfa4f19ea7800802e09d4773dbf23ee513f/docs/test/toolchain.md#run-the-qualification).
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
[QEMU 11.2.0 profile](https://github.com/Mega-DOS/Core/blob/320aecfa4f19ea7800802e09d4773dbf23ee513f/docs/test/toolchain.md#select-the-emulator).
Pass the same engine arguments in `TOOLCHAIN_ARGS` for the three-boot
control and `COMPILER_ARGS` for the compiler run. Compare the `unit.s`,
`unit.obj` and `unit.exe` files and the recorded results across engines.

The observer prints its private evidence directory. Set
`COMPILER_ARGS="--evidence-root=/path/to/private/directory"` to move it.
Check `outcome`, both working tree flags and the source identities in
`report.json`. The field `buildchain` names the seed revision and
`compiler_revision` names the source under test. The monitor accepts source
bytes and complete seeds. The reference link above is the only test
here that feeds an exported intermediate to a host tool. See
`external_calls` and `external_boundaries` in the compiler report.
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
for the programs and final recovery. A stack reservation does not measure
the compiler's dynamic stack use.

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
offset. Broader diagnostic coverage, dynamic stack measurements and the
later self-build milestones remain open too.
