# Two compiler paths through LD

Can either compiler build the linker that turns its output into a program?
Both still stop before completing [LD’s source](../ld/ld.c). Both can compile
the continuous pure core from `align` through `link_object`, including the
little-endian readers, section parser, image layout, symbol resolution and
relocation application.

- [Print assembly on the host](#reproduce-on-arm64-macos) with TinyCC.
- [Run both versions on Q35](https://github.com/Mega-DOS/Core/blob/main/docs/test/ld-trial.md#run-the-trial)
  and check their answers against Clang.

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

## Reproduce on arm64 macOS

From Buildchain, use Git, Make, Python 3.9 or later and Apple Clang 21.0.0.
This quick start needs a new sibling directory for the
[TinyCC source](#tinycc). It runs entirely on the host.

Build the [experimental adapter](#tinycc-trial) and [test it](#test-tinycc-trial).

```sh
git clone --no-checkout https://repo.or.cz/tinycc.git ../tinycc
git -C ../tinycc switch --detach 3d75aa81765c1231b00a54249e3febb3619f0fb0
make tinycc-trial test-tinycc-trial TINYCC=../tinycc
```

Take the function directly from the linker and append a caller.
Send both to [`md-tcc`](#md-tcc).

```sh
(grep '^static unsigned align(' experiments/ld/ld.c
 printf '%s\n' 'long program_main(void) { return align(513, 512); }') | .build/ld-trial/md-tcc
```

Look for the local label `align:`, the exported `.globl program_main`
and a `call align` in the caller. You now have [assembly for AS](../as/README.md#accepted-text).
The [guest trial](https://github.com/Mega-DOS/Core/blob/main/docs/test/ld-trial.md#read-the-results)
checks the return value.

## Read a COFF field

From the same checkout, ask the adapter to translate all three readers.
The input below represents eight bytes at an odd offset. The zero at the
start is padding. The top bit of the last byte must reach bit 63.

```sh
(
  printf '%s\n' 'typedef unsigned char uint8_t;' 'typedef unsigned long uint64_t;'
  printf '%s\n' 'static const uint8_t obj[] = {0,16,50,84,118,152,186,220,254};'
  sed -n '/^static unsigned u16(/,/^static uint64_t u64(/p' experiments/ld/ld.c
  printf '%s\n' 'long program_main(void) { return u64(1); }'
) | .build/ld-trial/md-tcc
```

Look for `leaq obj(%rip)`, two byte loads in `u16` and a shift by 32 in
`u64`. The first `u32` result has to survive the second call. TinyCC
assigns it four bytes at `-12(%rbp)`. A wider store there would overlap
the argument at `-8(%rbp)`.

[Core’s reader test](https://github.com/Mega-DOS/Core/blob/main/docs/test/coff-reader.md)
uses a whole object and checks the same value, `0xfedcba9876543210`, in
the guest. Both paths use a staged read-only array. LD normally fills
writable storage from its input stream. The [section parser](#parse-a-table) works with staged input.
Both trial compilers stop at the headers in [the original LD](../ld/ld.c).
The [guest rebuild](../ld/README.md#rebuild-ld) uses a separate,
self-contained [linker source](../ld/bootstrap.c).

## Compare section names

LD calls `equal` with an object address, a section name and a byte count.
A name occupies eight COFF bytes. The local table adds a ninth byte for
a terminator. On this target three padding bytes precede the attributes at
offset 12. Each record occupies 40 bytes. The [guest comparison](https://github.com/Mega-DOS/Core/blob/main/docs/test/sections.md)
checks all six records and the seven zero-filled pointer slots, then runs
the comparison across exact matches, mismatches and shorter counts.

CC handles the needed [C subset](../ccstream/README.md#compare-section-names)
in the guest. On the host the adapter supplies `bool`, `true` and `false`
as preprocessor definitions for `_Bool`, `1` and `0`. TinyCC still parses
the original function and lays out the declarations. Its upstream backend
usually records branch lists in encoded displacements. The adapter instead
tracks jump destinations as positions in the assembly listing and inserts
labels before writing the result. AS chooses the encodings.

## Parse a table

The same translation now includes [LD’s `read_sections`](../ld/ld.c).
The caller supplies section count and symbol table offset from the staged
object. The [guest compiler](../ccstream/README.md#parse-the-section-table)
and the host adapter emit indirect stores for the index and fields.
TinyCC uses `((void *)0)` for C23 `nullptr`. The adapter emits the
anonymous strings after the input bytes in `.rdata`. It also handles
materialized comparisons, multiplication and unsigned 32-bit division.
A spilled record address still occupies eight bytes when it points at
a four-byte field.

Run [the parser trial](https://github.com/Mega-DOS/Core/blob/main/docs/test/read-sections.md)
with matching seeds. The host adapter still depends on TinyCC’s own parser
and register allocator.

## Lay out a PE image

[`layout_case.py`](layout_case.py) splices `align`, `write_le`, `copy` and
`layout` byte-for-byte from LD. It supplies one staged section and checks the
header cursor, section addresses and copied payload. CC and the TinyCC adapter
import this same source fixture in their host tests; Core uploads it unchanged
for both guest paths.

This step adds writable byte storage and a global output cursor, byte stores,
`sizeof`, decoded binary string tables and a variable right shift. AS accepts
the shared `movb byte-register, (register)` and `shrq %cl, register` forms.
That isolated layout extract stops before symbol resolution and relocation;
the next fixture adds them without adding streams or final publication.

## Link one staged object

[`link_object_case.py`](link_object_case.py) extends that byte-identical slice
through `valid_name`, `resolve`, `addr64`, `patch` and `link_object`. The
shared caller presents a canonical AMD64 COFF object with `.text`, `.rdata`,
`.data`, `.bss` and `.mdabi`, including a long `program_main` symbol. The
caller checks the length and every byte of the inner 2,560-byte PE against
an independently packed image, including headers, padding, one `REL32`
displacement and two `ADDR64` pointers. It also checks the section RVAs
and diagnostic state. To exercise the caller with Clang, translate it through
CC, AS and LD, and verify detection of a flipped bit at every byte offset,
run the following host checks.

```sh
make test-stream-compiler test-bootstrap-linker MD_CORE=../Core-cc65
```

[Core’s comparison](https://github.com/Mega-DOS/Core/blob/main/docs/test/link-object.md)
retains the [original caller](https://github.com/Mega-DOS/Buildchain/blob/fff82fac3d6d199bb93756ccf0cbd23e651e533d/experiments/ld-trial/link_object_case.py)
for replay. That version checked 13 image bytes. Use the guide’s pinned
checkout for the historical case. Guest CC and the host TinyCC adapter
produce separate listings. Guest AS and seed LD turn each listing into an
outer program that runs the linking core. The [complete LD replacement](../ld/README.md#rebuild-ld)
separately exercises stream input and publication.

## What each path does

### From C to assembly

The upstream TinyCC driver at this revision rejects `-S`. Its normal
x86-64 backend writes instructions directly. Mega-DOS needs names and
operands so [AS](../as/README.md#accepted-text) can handle compiler output
and handwritten assembly alike.

[Our compiler](https://github.com/Mega-DOS/Buildchain/issues/6) reads a
C source buffer inside Mega-DOS. Its [integer rules](../ccstream/README.md#integer-expressions)
determine where to discard the high 32 bits of a register.

[The TinyCC experiment](https://github.com/Mega-DOS/Buildchain/issues/7)
keeps the upstream preprocessor, parser, value stack and register allocator
on the host. [The replacement backend](tinycc.c) emits assembly for
function entry, return, calls, loads and integer operations. It accepts
four- and eight-byte frame slots and rejects attempts to encode instructions
directly.

### From assembly to a running program

The guest passes both listings to the same assembler and [linker](../ld/README.md#input-and-output).
AS writes one AMD64 COFF object with the [experimental ABI marker](../as/README.md#object-and-memory-limits).
LD adds the entry stub that returns the program’s answer to the monitor.
In this test the host built that copy of LD. Rebuilding LD would require
translating the whole file and using the resulting linker on a second program.

## Check the complete linker source

After the [host quick start](#reproduce-on-arm64-macos), prepare the
[Core writer checkout](../../README.md#build-the-first-experiment) for
its stream header. Run this expected failure from Buildchain.

```sh
.build/ld-trial/md-tcc ../tinycc/include ../Core-cc65/test/guest/x86_64 < experiments/ld/ld.c
```

Expect exit 1 and an empty standard output. The diagnostic names the missing
`stdint.h` included by `streams.h`. The [earlier study](https://github.com/Mega-DOS/Design/blob/ebbb60c41e2af2a5ac2b4278c6ecd5d13a9d00e5/research/compiler-comparison.md#the-starting-line)
supplied temporary declarations to upstream TinyCC. That separate test
produced an ELF object with an unresolved `memset`.

## Reference

### TINYCC

Pass the path to a trusted local Git checkout of the [revision in the quick start](#reproduce-on-arm64-macos).
Relative paths start at the directory where Make runs. The builder checks
the revision and creates a temporary clone. It applies the code generation
changes there and leaves the supplied checkout alone.

### tinycc-trial

`make tinycc-trial TINYCC=../tinycc` builds
[`md-tcc`](#md-tcc) at `.build/ld-trial/md-tcc`.
The [builder](build_tinycc.py) uses [the pinned source](#tinycc)
and Clang on the host. It replaces the output only after a successful build.

### test-tinycc-trial

`make test-tinycc-trial TINYCC=../tinycc` builds a temporary adapter from
[the same input](#tinycc). The [tests](test_tinycc.py) check the
[symbolic call](#from-c-to-assembly) and reject incomplete or unsupported
inputs. A failing test makes the target fail.

### md-tcc

`md-tcc [include-directory ...]` reads one trusted C translation unit from
standard input. It searches the supplied directories for headers. It disables
the standard include paths. Use a fresh destination and discard it on error.

| Exit | Meaning |
| --- | --- |
| 0 | The adapter wrote [symbolic assembly](#from-c-to-assembly) to standard output. |
| 1 | Translation failed. Read standard error. The adapter publishes no assembly. |
| 2 | Input, setup or output failed. A short write can leave a prefix. |

The adapter accepts at most 128 KiB of source without embedded NULs.
Its separate 128 KiB text buffer reserves one byte for the terminator.
The tested subset uses direct calls, up to three integer or pointer
arguments, conditional jumps and a `long program_main(void)` entry.
Frames range from 16 to 96 bytes in 16-byte steps. The adapter limits the
translation to 1,024 jump sites and 64 represented static objects. It emits
read-only byte tables, the two initialized record shapes, zero-filled record,
pointer and byte arrays, typed scalar and pointer globals, byte frame accesses
and the cursor used by `layout`. Other aggregate layouts remain unsupported.
It still depends on the host C library, filesystem and generated headers.

## Source and credits

The original Mega-DOS sources are under the [project license](../../LICENSE).
The build uses [TinyCC](https://repo.or.cz/tinycc.git/commit/3d75aa81765c1231b00a54249e3febb3619f0fb0)
as a separate input. See its COPYING and individual file notices, including
the LGPL-2.1-or-later x86-64 generator by Shinichiro Hamaji based on
Fabrice Bellard’s work. Preserve the upstream terms for the combined build.
No upstream sources or combined binaries are checked in.
