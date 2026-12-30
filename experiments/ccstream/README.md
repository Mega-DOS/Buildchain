# Build a binary COPY on Mega-DOS

[COPY](copy.c) reads a byte, calls a C function to transform it and
writes the result. Change that one function and the same command inverts
every byte. [Core’s four-byte walkthrough](https://github.com/Mega-DOS/Core/blob/main/docs/test/native-copy.md#try-four-bytes-at-the-prompt)
starts with an empty monitor and shows every upload.

[Buildchain #5](https://github.com/Mega-DOS/Buildchain/issues/5) introduced
the [stream compiler](cc.c) alongside the [original compiler](../cc65/cc.c).
For the later linker experiment, see [integer expressions](#integer-expressions).

## Prepare the seeds

Use the [Core writer](../../README.md#build-the-first-experiment) and a
clean Buildchain checkout. For the exact COPY run below, follow
[Core’s setup](https://github.com/Mega-DOS/Core/blob/main/docs/test/native-copy.md#repeat-the-four-boots)
at Buildchain `629a3e7`. The [LD trial](../ld-trial/README.md) uses larger
CC and AS programs. Keep those builds separate.

From Buildchain, build the [three seeds](../../README.md#how-a-guest-build-works)
and run their host tests.

```sh
make stream-compiler test-stream-compiler assembler test-assembler linker test-linker MD_CORE=../Core-cc65
```

The [shared builder](../guest_tool.py) records both revisions, tool versions, input digest, working tree state, output size and SHA-256 in `manifest.json` beside each executable. Verify each pair before upload. The manifest is published last, with an attempt to restore the previous image on failure. The reference host uses Apple Clang 21.0.0 and Zig 0.14.1 supplying LLD 19.1.7 on arm64 macOS.

| Upload as | Seed at `629a3e7` | Bytes | SHA-256 |
| --- | --- | ---: | --- |
| CC | `.build/ccstream/CC.EXE` | 16,384 | `41d8a5d056da04b39602dc526b131a3965ae3e237db0b0dab0497da8a864f2e0` |
| AS | `.build/as/AS.EXE` | 11,264 | `85e0e365c416700fc5d7f761bd766efdb54cf025f57d0e8d4148a20bcabed3f7` |
| LD | `.build/ld/LD.EXE` | 8,704 | `62939cb7039081f213eff901d4b29072dc72766c1b90e16790181ac274e93f13` |

## Try the guest build

Upload the seeds under the names in the table. Upload [copy.c](copy.c)
as SOURCE. Use a four-byte INPUT containing `2F 2F 00 1D`.
Leave each intermediate in guest memory. Check for exit 0 at each step.

```text
create ASSEMBLY 32K
create CCLOG 512
run CC SOURCE ASSEMBLY CCLOG
create OBJECT 16K
create ASLOG 512
run AS ASSEMBLY OBJECT ASLOG
create COPY 16K
create LDLOG 512
run LD OBJECT COPY LDLOG
create OUTPUT 4
create LOG 512
run COPY INPUT OUTPUT LOG
exam OUTPUT 0
```

Expect 9,983 assembly bytes, a 3,260-byte object and a 3,584-byte program. OUTPUT contains the four bytes unchanged and LOG is empty. CCLOG reports the occupied arena in bytes and a stack sample. ASLOG contains `assembled` and LDLOG contains `linked`, each with CRLF.

To exercise a failure, keep INPUT and the successful OUTPUT. The monitor has 16 buffer slots. The first run above occupies 13 of them. Inspect the short result and its log before releasing those two slots for a retry.

```text
create SHORT 3
create SHORTLOG 32
run COPY INPUT SHORT SHORTLOG
exam SHORT 0
exam SHORTLOG 0
drop SHORT
drop SHORTLOG
create FINAL 4
create AGAIN 32
run COPY INPUT FINAL AGAIN
exam FINAL 0
```

Expect exit 2, an incomplete `2F 2F 00` prefix and `copy output full` with CRLF in SHORTLOG. The retry should exit 0 and copy all four original bytes into FINAL.

Repeat the first build from reset with one edit in the source. Change `return byte;` to `return 255 - byte;`. The same input now gives `D0 D0 FF E2`.

[Repeat the four boots](https://github.com/Mega-DOS/Core/blob/main/docs/test/native-copy.md#repeat-the-four-boots)
to check both variants automatically on Q35.

## How the runtime enters the link

When CC sees a definition of `long stream_main(void)`, it emits its own small assembly routines into the same stream as the translated C. AS makes a single object with the experimental `MD0-SYSV-LP64-NR` marker. The [ordinary linker](../ld/README.md) calls the generated `program_main` with the launch record in RDI and its byte count in RSI. No prebuilt helper object or host processing is needed. A plain `long program_main(void)` instead retains the earlier entry path without stream declarations.

The generated entry checks the [launch record](https://github.com/Mega-DOS/Core/blob/2fa29f49aa0308d114f37b7d9c7a7b179b4d5266/monitor/docs/program.md#counted-raw-transfers) before calling `stream_main`. It accepts zero arguments and at most three grants. Each role and handle must be distinct, each handle nonzero and each view and access right correct. RBX points to three private stack slots indexed by role while C runs. The wrapper restores RBX before returning. The [assembler additions](../as/README.md#accepted-text) support these record reads, unsigned branches and the `int $129` stream call.

Declare only the functions needed, using the forms in [copy.c](copy.c).

| Call | Result |
| --- | --- |
| `have_input()`, `have_output()`, `have_log()` | Zero if absent, otherwise the positive local handle |
| `read_byte()` | 0 through 255, −1 on EOF or −2 on error |
| `write_byte(byte)` | 0 on success, 2 on full output or 1 on another error including a value outside 0 through 255 |
| `write_log_byte(byte)` | The same result contract as `write_byte`, using the separate log stream |
| `diagnose("text")` | Best-effort diagnostic statement. CC expands the literal to byte calls that stop on the first loss. |

Each read or write requests one byte, tests the status in RAX and checks
the count in R8. There is no partial byte to retry. COPY returns 1 on a
missing input or output, 2 on a transfer failure and 0 on success.
`write_log_byte` lets a complete bootstrap tool preserve dynamic diagnostics;
`diagnose` remains the compact literal-only form. Both use the separate
optional log. The tools themselves require all three grants.

## Limits and verification

Use the [original arithmetic subset](../../README.md#scope) plus braced
`if`, a return at the end of any block, line and block comments and the
[stream declarations](#how-the-runtime-enters-the-link). End each function
with a return. Use ASCII names starting with a letter, up to 127 characters.
Diagnostic literals accept printable ASCII and the escapes `\r`, `\n`,
`\\` and `\"`. Use LF or CRLF without line continuations. CC does not
handle preprocessing, general pointers or arbitrary writable objects.

### Integer expressions

The [LD trial](../ld-trial/README.md#what-each-path-does) needs to round
a 32-bit offset on a 64-bit CPU. CC accepts `static` functions, `long` or
`unsigned` results and up to three parameters of either type. Entry points
and stream declarations keep their original types. Integer locals can be signed long or unsigned int.

Arithmetic on `unsigned int` wraps at 32 bits. A [32-bit register write](../as/README.md#accepted-text)
clears the high half before the caller uses the result as a `long`.
The operators `~` and `&` form bit masks. A signed `long` can represent
every `unsigned` value on this target. Two unsigned 32-bit operands also compare
correctly with signed 64-bit `<` after zero extension. When an int meets an
unsigned word, CC converts both operands to 32 bits first. Avoid signed overflow and unbounded recursion.
An explicit `int32_t` cast sign-extends bit 31 before the value participates
in a signed comparison or is passed to a wider signed parameter.

For runtime expressions CC accepts decimal and lowercase hexadecimal literals
through 4,294,967,295. A lowercase `u` selects unsigned int. Above the signed
int range, an unsuffixed decimal literal has type long and a hexadecimal
literal has type unsigned int. CC clears the upper 32 bits after loading
a high value as a signed immediate. Thus `4294967295u > 1` gives 1 and returning
`4294967295u` from a long function gives 4,294,967,295.

The two integer arms of `?:` determine the common type even though only one
runs. With `unsigned a = 0;`, the selected −1 in `1 ? -1 : a` converts to
unsigned int at the join. It widens to 4,294,967,295 on return from a long
function.

### Read a byte array

The [COFF trial](../ld-trial/README.md#read-a-coff-field) supplies two
leading declarations, `typedef unsigned char uint8_t;` and
`typedef unsigned long uint64_t;`. A read-only byte array can use a brace
list of decimal or hexadecimal bytes or a C string initializer. The compiler
also accepts the bounded set of arrays in the [layout extract](#lay-out-the-image).
Keep every index in bounds. There is no runtime bounds check.

Indexing promotes each byte to `int`. The left shift accepts a single
decimal count below the promoted left operand’s width. It binds more
tightly than bitwise OR. LD casts the upper half of an eight-byte value
to `uint64_t` **before** shifting by 32. CC supports this cast and
`uint64_t` results. The narrower reader still returns `unsigned`.
Local `uint8_t` and `bool` operands likewise promote to `int` before unary,
binary, shift and conditional arithmetic. Logical conversion tests the full
64-bit value before producing zero or one.

### Compare section names

The [section trial](../ld-trial/README.md#compare-section-names) adds
`bool` results, `true`, `false`, `!=`, read-only byte and void pointers,
and a counted `for` loop with an unsigned index and a prefix increment.
The body may be a braced block or an `if` with a single return. CC passes
the first three arguments in RDI, RSI and RDX. The byte count matters even
when a section name contains a NUL.

File-scope enums allow nonnegative decimal and lowercase hexadecimal
constants, earlier enumerators, products and sums. One structure can
contain a fixed character array followed by unsigned fields. CC accepts
an initialized table of those records and a zero-filled array of pointers
to them. Each initializer names the first member, then supplies the first
unsigned value. A constant index is checked during translation. A local
unsigned index relies on the program's own bounds checks.

### Parse the section table

The parser returns a pointer to a plain ASCII literal on failure and
`nullptr` on success. CC puts the literals in read-only storage. Local
record pointers can name a row or come from an indexed pointer slot.
A chained initializer can put the same address into both. A store through
`s->size` changes four bytes. A store to `by_index[i]` changes eight.

`&&` and `||` skip the right operand when the left decides the result.
This matters at the end of the name search, where `next` can be one past
the array. CC also handles `!`, `==`, `>`, `<=`, braced `else`, conditional
expressions with compatible pointers (including a null pointer), unsigned
division, block locals, unsigned `+=`, prefix increments and a conditional
`continue`.
The caller must supply valid indices and a nonzero divisor. General
structure assignment, arbitrary pointer dereference and preprocessing
remain outside this experiment.

### Lay out the image

The next LD extract keeps `layout`, `align`, `write_le` and `copy` unchanged.
It adds zero-filled byte storage, one zero-filled unsigned cursor, byte stores,
`sizeof` on known byte arrays, `uint64_t` parameters, variable right shifts,
void helpers and static local byte tables. Binary string escapes are decoded
into read-only bytes. The section table can decay to a record pointer for the
comparison in `layout`.

These forms remain deliberately tied to the extract: at most eight byte
objects and one writable unsigned global, no runtime array bounds checks,
and no general scalar or aggregate declarations. A void call can stand alone
as a statement. A single statement may form a `for`, `if` or `else` body.

### Link one staged object

The [`link_object` fixture](../ld-trial/link_object_case.py) keeps every
function from `align` through `link_object` byte-for-byte from LD. Its
canonical AMD64 COFF input contains text, read-only data, writable data,
zero-filled storage, a long symbol name and all three relocations consumed by
the linker. The caller checks section addresses and compares all 2,560 bytes
of the linked image with an independently packed answer. This includes the
entry stub, one `REL32` displacement, two `ADDR64` values and all padding.

This extract adds signed 32- and 64-bit typedefs and constants, character
literals, a second record shape, typed scalar and pointer globals, byte
locals, direct pointer loads and stores, and record access through global and
indexed pointers. CC also emits signed and unsigned 64-bit comparisons,
prefix decrement, a direct record-field increment, unconditional `continue`
and remainder. Address-written integer locals start at zero so the callee
can fill them safely.

A literal divisor for `%` must be a positive power of two. In signed
arithmetic a nonzero remainder keeps the dividend’s sign, so `-3 % 2` gives −1.
Remainder binds as tightly as multiplication, so `6 + 5 % 4` gives 7.
For a variable divisor, the common arithmetic type must be unsigned int.
With unsigned `a = 7` and `b = 4`, both `a % b` and `a % 4` give 3.
The caller must keep variable divisors nonzero.

Globals use the recognized scalar, pointer, record and array forms.
Arbitrary pointer arithmetic and aggregate assignment remain unsupported.
Stream ingestion, allocation of arbitrary input sizes and final publication
remain outside the staged program.

### Storage and exit status

CC accepts 128 function names including the integer stream routines.
Each function can have up to 32 locals including parameters. While emitting
a function, CC tracks the most slots needed at once for locals, pending
arguments and expression temporaries. It then patches the prologue with
that many eight-byte slots rounded up to 16 bytes. Both compilers keep
pending values in those slots so RSP stays 16-byte aligned at every call,
including calls inside later arguments. A function needing no slots keeps
just its saved frame pointer and return address. Adding a small signed
literal to an integer uses an immediate instruction. CC allows 64
nested statement and expression levels. Source and assembly share
496 KiB. CC reserves a 256 KiB stack and samples it during parsing.
A generated program gets the [default stack](../ld/README.md#input-and-output).
A sample does not establish maximum use.

| CC exit | What to do |
| --- | --- |
| 0 | Pass the complete assembly to AS. |
| 1 | Read the diagnostic. Correct the source or increase the destination and retry. |
| 2 | Check the launch record, stream grants and diagnostic capacity. |

CC stages the translation before writing. A short write can leave a
prefix. Discard incomplete assembly and retry with fresh destinations.

## Bootstrap replacement

[`bootstrap.c`](bootstrap.c) is the complete preprocessing-free replacement
compiler. Seed CC translates it, seed AS assembles it and seed LD links it.
The resulting compiler can rebuild that same source, the complete AS and LD
sources, and an independent C program without a host include, helper object or
source splice.

```sh
make test-bootstrap-compiler MD_CORE=../Core-cc65
```

The native reference test exercises both the seed chain and the replacement
compiler. It assembles and links every generated translation unit, checks the
496 KiB arena and artifact bounds, verifies failed publication and retries,
and compiles a separate program returning 29. This is reference evidence;
[Core #85](https://github.com/Mega-DOS/Core/issues/85) drops all three seeds,
uses the rebuilt CC, AS and LD together, and runs that second program.

The [three-boot test](https://github.com/Mega-DOS/Core/blob/eb324e30039bfddfb7d7194b389435084feb5703/docs/test/toolchain.md)
checks that the replacements can build themselves again and give the right
answers. In a separate test the seed CC builds [the new C23 compiler](../../compiler/README.md)
from a different source. That compiler still needs Stage 0 to build it.

### Capacity checks

All three `test-bootstrap-*` tool targets run the [capacity tests](test_capacity.py)
once per Make invocation. To see just the measurements and boundary tests, run

```sh
make test-bootstrap-capacity MD_CORE=../Core-cc65
```

The old 64, 32 and 16 KiB checks counted only the C source of CC, AS and LD.
Stage 0 keeps that source **and** its generated assembly in the same 496 KiB
arena. The test checks CC's reported use against their combined length. It
requires at least 16 KiB free after seed CC and 24 KiB after replacement CC
for each tool. A long comment can fit where a shorter expression fails.

For the [Design #45](https://github.com/Mega-DOS/Design/issues/45#issuecomment-8208652611)
comparison, the test adds a function with 69 copies of `x=x*3+6;` to
`bootstrap.c` in memory. Padding to the same length leaves stock assembly
unchanged. At this revision the function takes the source to 65,515 bytes
and assembly to 417,896. The 24,493 bytes left exceed the seed reserve by
8,109 and miss the replacement reserve by 83. Translation succeeds. The
replacement **reserve check** rejects this variant. The test recomputes
both margins so a change to code generation can improve them.

Each row below is a complete tool build. Both chains must also fit these
[output buffers](bootstrap_test.py), in KiB.

| Building | Assembly | COFF object | PE image |
| --- | ---: | ---: | ---: |
| CC | 448 | 128 | 96 |
| AS | 256 | 128 | 64 |
| LD | 128 | 32 | 32 |

The tests run two complete chains on the host, one built from the seed
sources and one from the three `bootstrap.c` files. Each line gives the
source length, then the space **left**. Arena, assembly, object, image and
`.bss` values are bytes. Other values count free table entries.

- CC tracks function names, constants, fields and global objects. The 128
  function names include declarations.
- AS can use 2,048 symbols and 4,096 fixups. Local references can use both
  tables without appearing in the object.
- LD accepts 1,024 COFF symbols, 4,096 relocations and 768 KiB of uninitialized
  data before page rounding. The tests check LD's counts against the COFF
  header and section records. A small image on disk can still fill `.bss`.

The [counters](counters.c) and [reporting code](capacity_main.c) run only
in the host harness. Host `stack_sample=0` supplies no stack measurement.
The tests cross the former source limits with padding, fill the arena to
each reserve and check the next byte. Both chains also fill the physical
CC arena, AS source and object workspaces, LD input and each table listed
above. Each extra byte or entry must fail. A stream one byte short may
contain a prefix. The test discards it and requires a complete retry in
the exact space needed. The three-boot test above checks execution and
reproducibility in the guest.

### Checks

The [host tests](test_cc.py) run CC, AS and LD with counted streams.
A [small model](model.py) interprets the COPY assembly to vary record
lengths, grant order, handles and trap responses on an Arm host.

For [Buildchain #22](https://github.com/Mega-DOS/Buildchain/issues/22),
[bootstrap tests](test_bootstrap.py) send the same short programs through
both native compilers and seed AS and LD. They compare the modeled assembly
results with worked LP64 answers and Clang’s optimized x86-64 C23 IR, record
RSP modulo 16 before each call, and check that unsupported remainders
publish no assembly.

[Core #75](https://github.com/Mega-DOS/Core/issues/75) runs COPY on Q35.
[Core #76](https://github.com/Mega-DOS/Core/issues/76) checks the integer
operations on alignment, the three little-endian readers and the section parser from LD.
[Core #78](https://github.com/Mega-DOS/Core/issues/78) carries the same two
compiler paths through LD's pure `link_object` core.

*Co-authored by Mega-DOS contributors and OpenAI Codex.*
