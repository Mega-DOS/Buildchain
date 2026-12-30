# Build the first native C23 compiler on Mega-DOS

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

[Buildchain #21](https://github.com/Mega-DOS/Buildchain/issues/21) starts the
[production compiler](https://github.com/Mega-DOS/Buildchain/issues/20).
The existing [Stage 0 compiler](../experiments/ccstream/README.md) can compile
the complete [new compiler source](cc.c) in one pass. After that build we
remove Stage 0 CC. The new compiler translates 83 independent programs and
the existing AS and LD turn each one into a runnable image.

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

## Reproduce the checks

Start in Buildchain. Follow [the host prerequisites](../README.md#build-the-first-experiment)
to prepare the clean Core writer at `ac82d547e7a8ab3bd1ab0c38ef29e6761cb0c3ab`.

```sh
make test-compiler MD_CORE=../Core-cc65
```

For the native run use two additional checkouts. The running Core owns
the monitor and observer. The earlier Buildchain owns the three seed tools.
Keep this compiler checkout separate from both. Skip the clone commands
if the matching directories already exist.

```sh
git clone --no-checkout https://github.com/Mega-DOS/Core.git ../Core
git -C ../Core switch --detach eb324e30039bfddfb7d7194b389435084feb5703
git clone --no-checkout https://github.com/Mega-DOS/Buildchain.git ../Buildchain-reviewed
git -C ../Buildchain-reviewed switch --detach 9ab82c03c4db6270562156b416c1a30329f31939
```

[Set up QEMU and the pinned firmware in the running Core checkout](https://github.com/Mega-DOS/Core/blob/eb324e30039bfddfb7d7194b389435084feb5703/docs/test/toolchain.md#run-the-qualification).
Use its Apple seed profile with Apple Clang 21.0.0, Zig 0.14.1's LLD 19.1.7
and QEMU 10.0.12. Put Zig on PATH. If using Core's Python installation of
Zig, run `export PATH="$PWD/../Core/.build/tools/ziglang:$PATH"`.

```sh
make -C ../Core build
make -C ../Buildchain-reviewed stream-compiler assembler linker MD_CORE=../Core-cc65
make compiler-q35 CORE=../Core STAGE0=../Buildchain-reviewed
```

The observer prints its private evidence directory. Set
`COMPILER_ARGS="--evidence-root=/path/to/private/directory"` to move it.
Check `outcome`, both working tree flags and the source identities in
`report.json`. The field `buildchain` names the seed revision and
`compiler_revision` names the source under test. The monitor accepts source
bytes and complete seeds. Intermediate exports are inspection copies.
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
| Definitions, including the entry | 31 |
| IR per function | 127 nodes |
| Nested expression and lowering calls | 24 each |

There is no heap. The log records input and output bytes and the largest
IR used by one function. The guest report records per-command timings,
reserved frames, buffer use, PE stack requests, static call depth in bytes
for the programs and final recovery. A stack reservation does not measure
the compiler's dynamic stack use.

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
A function has a single return statement, either a void parameter list or
one named integer parameter, and an integer result. The entry is
`long program_main(void)`. Other definitions require `static`.

Everything outside those forms remains implementation work. In particular,
object pointers, more integer ranks and literal forms, shifts, division,
remainder, comparisons, bitwise and logical operations, assignments,
general declarations, more arguments, control flow, preprocessing,
aggregates, floating point and separate compilation remain open.
Diagnostics currently identify the first error by zero-based physical byte
offset. Broader diagnostic coverage, dynamic stack measurements and the
later self-build milestones remain open too.
