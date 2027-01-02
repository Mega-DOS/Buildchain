# Build the first native C23 compiler on Mega-DOS

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

[Buildchain #21](https://github.com/Mega-DOS/Buildchain/issues/21) starts the
[production compiler](https://github.com/Mega-DOS/Buildchain/issues/20).
The existing [Stage 0 compiler](../experiments/ccstream/README.md) can compile
the [host-preprocessed compatibility source](#assemble-the-compiler-source) in one pass. After that build we
remove Stage 0 CC. The new compiler translates 83 arithmetic programs and
the existing AS and LD turn each one into a runnable image. The
[workspace check](#compile-beyond-8-kib) runs additional file inventories
through the same tools, including an 11,089-byte translation unit. Eleven more
callers use native AS and a separate [reference link](#call-an-external-helper)
to test [Buildchain #23](https://github.com/Mega-DOS/Buildchain/issues/23).
The [CHARMAP helper](#export-a-charmap-helper) exercises the other side
of that call with a definition exported by the new compiler.
The [FILTER check](filter.md) builds two ordinary C objects and a raw
stream entry in a separate boot. It calls the helper for every input byte
and tests short writes and recovery with guest LD.

## Run on AMD64 Linux

Use Python 3.9 or newer, Make, Clang with C23 support, GNU binutils and the
Linux C library development files. This path builds the production compiler
and executes its generated code on Linux. It needs no Core checkout or guest.
From Buildchain, build the witness, run it and read its full result.

```sh
make compiler-linux
work=.build/compiler-linux
"$work/witness" 3 3>"$work/result"
cat "$work/result"
```

Expect `0000000100000001`. The argument `3` names a writable result
descriptor opened by the shell. The Linux entry calls `program_main`
and writes exactly 16 hexadecimal digits plus LF to that descriptor.
A process status of zero means the entry delivered the result. Standard
input, output and error remain available to the program.

Repeat using a private source edit. Increasing the final addition by one
changes the low word from 1 to 2, while the high word stays 1.

```sh
sed 's/1 + bump/2 + bump/' compiler/witness.c >"$work/edited.c"
time python3 -B compiler/linux.py -o "$work/witness" "$work/edited.c"
time "$work/witness" 3 3>"$work/result"
cat "$work/result"
make test-compiler-linux
```

Expect `0000000100000002`. Pass additional C files after the first to
translate them separately, as in the [caller and helper](#request-ordinary-program-objects)
example. A helper edit changes that result from `000000000000002a` to
`000000000000002b`.

For a counted stream program, declare `long stream_main(void)` and select
`--stream`. The fixed Linux runtime calls that entry and serves single-byte
reads and writes on the three standard descriptors. A descriptor grants
access only if its open mode allows the requested direction. Reads
distinguish EOF and an I/O error. Writes report success, a full destination
or another I/O error. Both FILTER files go through production CC.

```sh
python3 -B compiler/linux.py --stream -o "$work/filter" compiler/filter.c compiler/transform.c
printf '\000\376\377\001\000\r\n' >"$work/input"
"$work/filter" 3 <"$work/input" >"$work/output" 3>"$work/result"
od -An -tx1 "$work/output"
cat "$work/result"
```

Expect bytes `01 ff 00 02 01 0e 0b` and result `0000000000000000`.
The focused test also checks EOF, a closed output pipe and a helper edit
whose seven output bytes are `02 00 01 03 02 0f 0c`.

### Inspect the build

The driver prints a fresh sibling directory for each attempt. Clang builds
`CC` there with the same recipe as `make compiler-host`. The
[Linux adapter](linux_cc.c) includes the ordinary [compiler entry](cc.c)
and serves both named and counted inputs. For each translation, CC opens
the original root path and records its bytes in the indexed `.source` file
once a bounded read completes. CC saves each header's bytes in the indexed
`.headers` capture once its bounded read completes, including bytes that
fail source validation. Each translation in `report.json` lists
its headers with the selected absolute path, device and inode, and capture
file, byte offset, size and SHA-256. These identities describe the bytes
CC acquired and survive a later include or translation failure. CC refuses
its own evidence files as source inputs, including aliases. Read the
unaltered `.s` and `.cc.log` files for assembly and diagnostics.

GNU AS reads the separate `.elf.s` files. The driver removes an exact
leading `.role program` line, aligns the base of the first `.bss`
declaration to eight bytes and appends the ELF non-executable stack note.
The program instructions, labels and compiler-supplied padding pass through
verbatim. The driver checks the compiler's diagnostic records for exactly
one selected function with no arguments. GNU LD combines the translated
objects, resolving their mutual references. GNU objcopy makes all other
program definitions local while leaving stream imports available to link.
Clang compiles [the fixed Linux entry](linux_runtime.c) and invokes the
resolved GNU linker with the system startup objects and C library. Read
`link.log` for that invocation.

`report.json` records tool paths, versions and executable sizes, the commands
and elapsed times in nanoseconds, every translation's compiler and input, and
byte counts and SHA-256 identities for the sources and artifacts. Its `image`
identity describes the linked candidate. The driver refuses an output path
that names an input source, including an acquired header or an alias. A successful
command moves the candidate to `-o` with one rename on the destination
filesystem. An existing executable retains its ordinary permission bits
on replacement. A non-executable file takes the candidate's executable mode.
The report records a rejected publication and retains the staged image.
A failed compile, link or publication leaves a saved executable runnable.
To exercise a counted short write, pass `--assembly-limit 8`. The attempt
retains the eight-byte prefix and the diagnostic. Direct CC also diagnoses
a refused write to its assembly output, including a full device or a closed
pipe. Run the saved executable after a failed build, then repeat the build
with the default capacity.

The Linux reference run at [7a797d5](https://github.com/Mega-DOS/Buildchain/commit/7a797d5ac496cfdd762a0b3964d2beae1ede4063)
used `/usr/bin/clang` (Clang 23.1.8) and
`/usr/bin/as`, `/usr/bin/ld` and `/usr/bin/objcopy` (GNU binutils
2.47.20260726). The 284-byte witness produced 757 bytes of raw assembly,
a 1,040-byte assembler object, a 1,192-byte localized object and a
13,016-byte ELF executable. Clang bootstrapped the 90,400-byte CC
in 1.10 s. Translation took 1.3 ms, assembly 2.1 ms, the relocatable link
2.1 ms, localization 1.5 ms, entry compilation 638 ms, final linking
32 ms, publication under 1 ms and execution about 1 ms. The complete
build took 2.00 s. The same host built the 13,392-byte FILTER executable
in 1.36 s and ran it in about 1 ms.

### Compile at compiler scale

[Buildchain #34](https://github.com/Mega-DOS/Buildchain/issues/34) keeps a
larger host-only qualification separate from the short Linux witness. One
translation defines 192 reachable leaf functions, sixteen reachable
aggregators and `program_main`. The 2,304
independently predictable values form one arithmetic series; no generated
function or declaration is dead. Its source and combined workspace charge
are larger than the current 64,784-byte, 478,907-byte Stage 0 compiler build,
and its 209 definitions exceed the compiler's current 117 functions. Build
and run the single translation without a Core checkout.

```sh
make compiler-scale
work=.build/compiler-scale
"$work/program" 3 3>"$work/result"
cat "$work/result"
make test-compiler-scale
```

Expect `0000000294fa2d80`. The generator's `--change 1` option changes the
last value in the last leaf, and therefore the independent answer, by one.
The focused check builds both variants and requires different executable
bytes. It rebuilds hosted CC with a workspace equal to the substantive
translation's measured source-plus-assembly charge; it does not pad or split
the input. A further live assignment in the last leaf must report `workspace
full` at its physical offset without publishing partial assembly or replacing
the working executable. An exact-fit retry must reproduce the saved image
byte for byte.

For each translation, `report.json` records source, assembly, their combined
workspace charge, peak IR rows and function count under `requirements`.
The artifact identities and stage times account for CC, GNU AS, the
relocatable GNU LD step, objcopy, the runtime object and the final link.
The hosted capacity adapter defaults to a 1,048,576-byte shared backing,
524,288 assembly bytes, 65,536 diagnostic bytes and 256 signature rows (255
usable). The Linux driver records those bounds under `compiler_limits`;
`--workspace-limit` can select a smaller backing for a measured run. The fixed
Stage 0 adapter remains at 40,960 shared bytes, 32,768 assembly bytes, 4,096
diagnostic bytes and 32 signature rows (31 usable). Both adapters use the same
scanner, parser and emitter. GNU AS and LD have no lower configured capacity
in this run.

The fixed enum adapter packs a source offset below 65,536 with its value. The
hosted [enum adapter](host_enum.h) keeps separate 64-bit name offsets and
values. The Linux boundary check places a typedef at offsets 65,535 and 65,536,
then uses a typedef, record tag, field, static object, parameter, local,
enumerator and function after byte 70,000. All other retained source positions
already occupy 64-bit file, name, record, local or IR-origin rows; active
cursors are unsigned and the Linux driver caps backing at 16 MiB.

The qualification also computes a 384-byte fixed-frame call path from the
production-CC-generated System V assembly. That figure deliberately excludes
the separately Clang-compiled Linux entry and C library; it is not a whole
process stack bound.

| Requirement | Current Stage 0 compiler build | Linux scale qualification |
| --- | ---: | ---: |
| Source input | 64,784 bytes | 196,023 bytes in one translation |
| Reachable definitions | 117 compiler functions | 209 generated functions |
| Assembly output | 414,123 bytes | 370,857 bytes |
| Source plus assembly | 478,907 bytes in the Stage 0 arena | 566,880 bytes; exact hosted fit |
| Stack measurement | 4,080-byte compiler bound | 384 generated-code bytes; runtime excluded |
| Assembler product | 99,597-byte compiler object | 85,080-byte ELF object |
| Linked program | 80,896-byte compiler PE | 94,976-byte ELF |

One reference scale run used the tool versions above. Its bootstrapped CC
was 90,400 bytes; the host executables were 137,368-byte Clang,
829,976-byte GNU AS, 1,594,224-byte GNU LD and 189,168-byte GNU objcopy.
The combined and localized objects were each 85,232 bytes and the fixed
runtime object was 1,912 bytes. These host executable sizes describe that
installation, not compiler capacities; the report records them so another
run can identify what actually handled assembly and linking.

### Run Stage 0 on the same host

Build the Stage 0 replacement tools with the same counted stream adapter.
Use the resulting Stage 0 compiler for the arithmetic example and GNU AS
and LD for its Linux executable.

```sh
stage0=.build/stage0-linux
stage0_clang=${CLANG:-clang}
mkdir -p "$stage0"
for tool in ccstream as ld; do
    "$stage0_clang" -std=c23 -Wall -Wextra -Werror -O2 \
        "experiments/$tool/bootstrap.c" experiments/ld/bootstrap_host.c -o "$stage0/$tool"
done
"$stage0_clang" -std=c23 -Wall -Wextra -Werror -O2 -c compiler/linux_runtime.c -o "$stage0/entry.o"
linux_ld=$(command -v ld)
stage0_run() (
    candidate=$(mktemp "$stage0/.linear.XXXXXX") || exit 1
    trap 'rm -f -- "$candidate"' EXIT
    "$stage0/ccstream" 32768 4096 <"$1" >"$stage0/linear.s" 2>"$stage0/linear.log" &&
    as --64 -o "$stage0/linear.o" "$stage0/linear.s" &&
    "$stage0_clang" --ld-path="$linux_ld" -no-pie -Wl,-z,noexecstack \
        -o "$candidate" "$stage0/linear.o" "$stage0/entry.o" &&
    mv -fT -- "$candidate" "$stage0/linear" &&
    "$stage0/linear" 3 3>"$stage0/result" &&
    cat "$stage0/result"
)
time stage0_run experiments/cc65/linear.c
sed 's/total = 2/total = 3/' experiments/cc65/linear.c >"$stage0/edited.c"
time stage0_run "$stage0/edited.c"
```

Expect `000000000000001d` (29) and `000000000000001e` (30). In the
same reference run, the Stage 0 example was 206 source bytes, 838 assembly
bytes, 1,048 object bytes and 12,960 executable bytes. Translation took
0.8 ms, assembly 2 ms, linking 29 ms and execution about 1 ms.

The linker writes a sibling candidate and the recipe replaces `linear`
after a successful link. Try an unresolved call, check the saved image
and then define the missing helper.

```sh
cp -p "$stage0/linear" "$stage0/linear.saved"
cat >"$stage0/unresolved.c" <<'EOF'
long extern_foo(void);
long program_main(void) { return extern_foo(); }
EOF
if stage0_run "$stage0/unresolved.c" 2>"$stage0/unresolved.log"; then
    printf '%s\n' 'unexpected successful link' >&2
else
    grep -F 'undefined reference' "$stage0/unresolved.log" &&
    cmp "$stage0/linear.saved" "$stage0/linear" &&
    "$stage0/linear" 3 3>"$stage0/saved-result" &&
    cat "$stage0/saved-result"
fi

sed '1c\long extern_foo(void) { return 31; }' "$stage0/unresolved.c" >"$stage0/corrected.c"
stage0_run "$stage0/corrected.c"
```

Expect an undefined reference to `extern_foo`, the same image bytes and
result `000000000000001e` (30) from the saved program, and
`000000000000001f` (31) after the corrected retry.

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

## Export a CHARMAP helper

[Buildchain #26](https://github.com/Mega-DOS/Buildchain/issues/26) starts
with Core's [public TUI header](https://github.com/Mega-DOS/Core/blob/8c8b02a5559bbc1472aa68ae68471d8ff81b5167/executive/include/public/md/executive/tui.h)
and [second client](https://github.com/Mega-DOS/Core/blob/8c8b02a5559bbc1472aa68ae68471d8ff81b5167/executive/test/tui_second.c).
Use that revision's [standalone installer](https://github.com/Mega-DOS/Core/blob/8c8b02a5559bbc1472aa68ae68471d8ff81b5167/tui/tools/build.py).
Run the [client check](test_charmap.py) from Buildchain to compare the
archive with a [direct link](charmap_link.md) of the required members.

```sh
make -C ../Core tui
python3 -B compiler/test_charmap.py --core ../Core
```

[CHARMAP](charmap.c) uses 2,000 cells in an 80 × 25 grid. Its
[helper](glyph_column.c) maps 40 slots to alternate columns. Slot 3
puts the cursor at column 7, row 2. The three UTF-8 bytes E2 94 8C must
put U+250C (┌) in cell 167 with both neighbors blank. The
[independent check](check_charmap.c) checks all 40 positions plus the
layout of each public data type used here. A cell occupies 12 bytes,
the array 24,000 and the screen descriptor 32.

The test copies only the public header, compiles the two sources
separately and runs both CHARMAP and the original second client with
the installed host archive. A missing or truncated archive must fail
a fresh link while the saved program still runs. Inspect `charmap.ll`
and `charmap.s` in the printed directory for Clang's independent
System V AMD64 reference. The client imports exactly `glyph_column`,
`tui_init`, `tui_clear`, `tui_label` and `tui_cursor`. The label call
uses all six integer argument registers.

| Register | Argument at the label call |
| --- | --- |
| RDI | Pointer to the screen |
| RSI | Rectangle x and y as two 32-bit integers, 7 and 2 |
| RDX | Width and height as two 32-bit integers, 1 and 1 |
| RCX | Pointer to the UTF-8 bytes |
| R8 | Byte count 3 |
| R9 | Ink `0x101020` and paper `0xffe280` as two 32-bit colors |

Production CC can now compile the helper as written. A non-static
definition exports its own name. A translation needs at least one
export, and only a definition named `program_main` must use the entry
signature. A compatible prototype can supply an existing signature
slot. Define a helper before its first call in the same source. Once
CC has emitted `.extern`, a later definition fails at its name.
For a bool parameter only the low argument byte supplies the value.

The [guest test](q35.py) sends the helper to NATIVE and its assembly
to AS. It [checks the object](charmap_proof.py) byte for byte, including
one external definition, a 32-byte allocation and the existing ABI 0
marker. The 48-byte stack charge includes saved RBP and the return
address. The host reference link uses this unchanged object with an
independent assembly caller. Q35 checks columns 7 and 79. It runs the
saved program again after invalid declarations, the refused client
and a one-byte-short assembly destination. The exact-fit retry must
match the saved assembly and log.

On the pinned seeds the 260-byte helper uses eight IR nodes. It
produces 448 assembly bytes, a 228-byte object and a 1,024-byte
reference image. A 447-byte destination leaves an incomplete buffer
that the monitor refuses to save or pass to AS.

## Read supplied headers

On both host and Q35 the [test inputs](headers.py) start with the
unchanged 1,014 bytes of CHARMAP. CC follows the include at byte 203
into Core's actual 3,508-byte [public header](https://github.com/Mega-DOS/Core/blob/24ec61fa46941c7dbd547f635877763c8ce6daed/executive/include/public/md/executive/tui.h).
It handles `#pragma once` at 287. Add one file at a time to see which
input the compiler needs next. Offsets are zero-based within that file.

| Supplied after CHARMAP | Stream bytes | First diagnostic |
| --- | ---: | --- |
| Public header | 4,545 | Header byte 300, missing `stddef.h` |
| Also `stddef.h` | 4,585 | Header byte 320, missing `stdint.h` |
| Also `stdint.h` | 4,647 | CHARMAP byte 492, `expected identifier` |

The two standard header inputs are **test declarations** for the three
LP64 names used by this public header. They define `size_t` as unsigned
long, `int32_t` as int and `uint32_t` as unsigned int. C23 supplies
`bool`. CC reads all eight structures, three enums and twelve public
prototypes through `tui_entry`. It returns to CHARMAP, reads the
`glyph_column` prototype, reserves storage for both the cell array and
screen, and processes the guarded call to `tui_init`. At byte 428 it
passes the screen pointer and style to [`tui_clear`](#call-a-void-function).
At byte 492 the local declaration `int x = glyph_column(3)` starts with
a type spelling the local parser does not yet accept. The client also
needs local structures, strings, wider aggregate arguments and general
field access.

**Input for this experiment.** The monitor supplies just one counted
stream. Append bytes `1E 48 0A` to the original main file to enable
header processing. Follow with zero to eight records, each a relative
name, LF, original header bytes and `1E`. That separator cannot occur
in ASCII source accepted here. [CC](parts/headers.inc) indexes the
records before parsing and compares names when it encounters a directive.
The sender supplies bytes in any order. The integrated preprocessor selects
active declarations and expands its supported object-like macros. There is no
guest filesystem lookup, directory grant, search path or installed standard
library in this check.

Both `#include "path"` and `#include <path>` use the same case-sensitive
keys. Allow 1–63 letters, digits, underscores, dots, hyphens or slashes.
Each component must be nonempty and cannot start with a dot. Require an
include on its own line between complete top-level declarations.
Spaces and tabs can separate the words and a trailing `//` comment
is allowed. Reject duplicate keys, incomplete records, cycles and
more than 32 header entries per translation. A header's `#pragma once`
suppresses subsequent visits, including through another header.
At most eight headers can be active. CC saves the parent cursor at
the line ending or EOF. On return it resumes there, counting CR and LF
separately. File ends also bound comments and token lookahead.

Sixteen integer typedef names share the file scope with functions.
The compiler reuses its existing integer types for aliases, prototypes,
function definitions and initialized locals. Compatible typedefs can
repeat. Conflicts and attempts to shadow a typedef fail. Other forms
of typedef and general preprocessing remain open. A parsing error inside a header gives its
key and local byte. Framing and stream errors use the whole stream.
The source total and reported external call sites count physical stream
bytes, so adding headers never shifts a main-file position.
If a unit exports nothing, `missing entry` points to the physical end
of the main file. For a 13-byte main file, the diagnostic stays at 13
as unused header contents grow the stream from 42 to 1,042 bytes.

C joins a backslash and a following newline before it recognizes
comments. CC currently refuses this pair at the backslash with
`unsupported line splice`. On entry to the main file or an included
file it checks for LF, CRLF and CR before reading directives or
skipping comments. The scan stops at that file's end. It never scans
unused header bodies for splices.

In the [continued comment test](headers.py), a line comment at the
end of an include continues over a block comment opener on the next
line. C therefore sees the function that returns 7. Ending the comment
early exposes a different definition that returns 8. The host checks
the original and the corrected spelling against Clang. CC refuses the
original at byte 22. The corrected spelling puts the opener on the
same line as the line comment. The [guest check](q35_headers.py) saves
the corrected assembly and program, verifies the refusals and executes
the saved and rebuilt programs. All three successful runs must return 7.
See `headers.splice` in the report for individual diagnostics and recovery.

The [client](headers.py) declares a column helper, includes a row helper
twice and uses a nested header for the two types. Storing 258 in an
unsigned byte gives 2. Row 2 at width 80 plus column 7 gives **167**.
The [host test](header_host.py) also gives Clang the original files in
a separate directory for an independent check. [Q35](q35_headers.py) uses guest
CC, AS and LD. It keeps the assembly and executable, refuses malformed
inputs and the three public cases, checks both saved products, runs
the earlier program again and repeats the build. A separate ordinary
caller resumes at the original call at 8,283. The FILTER and transform
translations must reproduce the earlier ordinary assembly. See
[filter.md](filter.md) for the separate three-object run.

The original raw streams retain their earlier diagnostics. Without the
fixture marker CHARMAP stops at byte 203, `tui/lib/tui.c` at 260,
`field.c` at 228 and the standalone public header at 287
(`expected type`). The input pass rejects the first UTF-8 bytes in
`tui_client.c` and `tui_second.c` at 2,049 and 1,690 respectively.

The host archive belongs to its host architecture. The
[counted native link](../experiments/as/README.md#assembling-ordinary-program-objects)
needs the ordinary program role on every object, including a compatible
TUI library. A native CHARMAP link and run remain open.

### Measure a record

[CC](parts/records.inc) accepts named, nonempty file-scope structures.
Use integer fields, earlier complete structures or enums and single pointers to
either, including pointers to the structure being defined. A leading
`const` qualifies the base type. Each comma-separated declarator owns
its own `*`. Tags, members of each structure and ordinary names have
separate namespaces. Forward declarations, pointer arithmetic, arrays
in structures and bit fields remain open.

Integer alignment equals width. Pointers use eight bytes and eight-byte
alignment. Place each field at the next multiple of its alignment and
round the final size up to the largest alignment. Nested structures
include their tail padding. Reject a size beyond 4,294,967,295 bytes
before adding a field or padding. Nesting can reach this limit in
just fifteen definitions.

The [layout client](records.py) uses the first 972 unmodified bytes of
the public header through `tui_screen`. Keep this successful prefix
test separate from the CHARMAP refusal above. The client checks
text length placement, rectangle height, screen size, alignment and
cursor placement. It then computes the byte position of cell 167's
paper colour in CHARMAP's array.

~~~c
return 167 * sizeof(struct tui_cell) + __builtin_offsetof(struct tui_cell, style)
       + __builtin_offsetof(struct tui_style, paper);
~~~

Each cell contains three 32-bit words, with paper last. Expect
**2,012** bytes, or (167 × 3 + 2) × 4. CC folds each `sizeof`,
`alignof` and single-member `__builtin_offsetof` query on a named
structure into an unsigned long literal. The built-in is a compiler
extension. No standard `offsetof` macro is supplied here.

The [host checks](header_host.py) compare separate declarations with
Clang, inspect the retained types and exercise the last tag, last field,
size overflow and maximum parser depth. The [Q35 check](q35_headers.py)
requires the saved program and its assembly to survive ten refusals.
It runs the saved program again and compares a fresh build with the
original. See `headers.records` and `builds["headers/records/client"]`
for the recovery and costs.

### Pass record pointers

The [focused AMD64 check](test_parameters.py) feeds CC the first
1,613 unchanged bytes of the public header and the two scalar fixtures.
This prefix ends immediately before the enum. It includes the unnamed
screen pointer at byte 986 and the named cell pointer in the same
declaration. CC translates this [caller](parameters.py) with both that
prefix and the entire unchanged header. The assembly must match.

~~~c
bool open_grid(struct tui_screen *screen, struct tui_cell *cells) {
    return tui_init(screen, 80, 25, cells, 2000);
}
~~~

Run from Buildchain with the pinned Core writer and a separate Core
checkout containing the public header and TUI implementation.

~~~sh
MD_CORE=../Core-cc65 python3 -B compiler/test_parameters.py --core ../Core
~~~

The host assembles CC's output and links it with Core's actual
`tui.c` and `field.c`. The screen pointer travels in RDI. The incoming
cell pointer moves from RSI to RCX. Columns and rows take RSI and RDX,
and the caller loads 2,000 into R8. The host verifies both dimensions
and the cell address. A capacity of 1,999 must preserve the earlier
screen, including a changed cursor. The original call then succeeds
again. This checks the calling convention on the host. The native
library and CHARMAP link remain open.

[Q35](q35_headers.py) checks the same caller's assembly and COFF
bytes. A separate, self-contained program passes two null pointers,
two nested call results and the literal 2,000. Its own callee checks
both pointers and returns 80 × 10,000 + 25 × 100 + 2,000 = **804,500**.
The harness keeps its assembly and executable through twelve refusals,
runs the saved program and checks a fresh build. See `headers.parameters`
in the report. The guest does not supply a TUI library for this test.

### Use the complete public header

[CC](parts/enumcommon.inc) accepts named file-scope enums with one or more
identifiers and an optional trailing comma. Each list starts at zero
and counts up by one. The names denote `int` constants and share the
ordinary namespace with functions and typedefs. A parameter or local
can hide a constant. Enum tags and struct tags share a separate namespace.
Explicit values, fixed underlying types and forward declarations remain
unsupported.

On this AMD64 target these nonnegative enums have the representation
of `unsigned int`, with four-byte size and alignment. CC retains the
declared tag in fields and signatures. It requires the same enum tag
when redeclaring a parameter or result, even where C allows the compatible
integer type. Integer conversions apply at calls and returns. CC accepts
`sizeof` and `alignof` on a complete enum. Member offsets require a struct.

The [full client](enums.py) uses the public focus, key and result
constants, passes a key, returns a result, and measures the controls
and event layouts. Expect **5,322,708**. The focused AMD64 check runs
both the generated assembly and an independent Clang build of the
original C. The [Q35 test](q35_headers.py) requires the same result,
checks the retained assembly and executable through eight refusals,
runs the saved executable and compares a fresh translation and link.
See `headers.enums` and `builds["headers/enums/client"]`. The conflicts
include the return type of `tui_input`, the scratch pointer in `tui_open`
and the const pointer in the final prototype. A separate check requires
the original `tui_init` relocation and caller bytes with the full header.

### Allocate static record storage

[CC](parts/storage.inc) accepts a single named object or fixed array per
file-scope `static struct` declaration. Use an earlier complete tag and
a positive integer literal extent. Omit the initializer or write `= {}` or
`= {0}`. Matching tentative declarations share storage. One explicit
definition is allowed. An object cannot share its file-scope identifier
with a function, typedef or enumerator.

CC checks the byte product before multiplication. It rounds the next
offset up to the record alignment and charges the padding and complete
extent against the existing 768 KiB BSS ceiling. AS reopens `.bss`
for each reservation, including any padding, then returns to `.text`.
Only referenced local labels need COFF symbols. LD gives the resulting
section writable zero-filled memory without adding file payload.

Pass `&screen`, `cells` or `&cells[1999]` to the matching record pointer
parameter. A subscript must be an in-range integer literal. CC refuses
`&cells`, whose type would be a pointer to the array. A parameter may
read or assign one direct `int` or `long` field of either signedness with
`->`. Supply a valid pointer to a live record. Stores through a const
pointer target or to a const field fail. Field displacements must fit
a nonnegative signed 32-bit immediate.

Run the [focused AMD64 test](test_storage.py) from Buildchain.

~~~sh
MD_CORE=../Core-cc65 python3 -B compiler/test_storage.py --core ../Core
~~~

The [caller](storage.py) keeps CHARMAP's declarations and guarded
`tui_init` call, adds an observer prototype and replaces the remaining
body. The observer checks both addresses, dimensions and all 2,000
initially zero cells, then writes the last cell. A second translation
with the same private object names supplies capacity 1,999 and must
return −1. Repeating the first call must find the saved screen and
last cell. The test runs CC's assembly and an independent C build
against Core's implementation. For ELF it requests the same eight-byte
BSS base alignment that AS supplies in COFF.

The [Q35 check](q35_headers.py) assembles that caller and checks its
COFF identity. It also builds a self-contained executable. A leading
byte forces three bytes of padding before the array and another four
before the screen. The program checks zero state, stores 17 and 42
through pointers to opposite ends and sets the screen row count to 25.
A second function receives the pointers in reverse order. Expect
**421,725**. Check six RIP-relative addresses in the object and linked
image, preserve the assembly and executable across twelve refusals, run
the saved image again and require a byte-identical retry. See
`headers.storage` and `builds["headers/storage/client"]`.

### Call a void function

CC accepts direct calls to declared void functions as statements.
The [wrapper](style.py) uses the original public header and the two
supplied integer headers. Its two colors differ from CHARMAP's.

~~~c
long clear_grid(struct tui_screen *s) {
    tui_clear(s, (struct tui_style){0x123456, 0xabcdef});
    return 73;
}
~~~

The first four argument positions can take a compound literal
of a named structure with exactly two `unsigned int` fields, including
typedefs for that type. Use the declared tag and two positional integer
literals, with an optional trailing comma. Each field can use all 32 bits.
This [one-word argument](ir.md#pass-two-unsigned-fields) occupies one
integer register. A pointer or a different tag with the same layout fails.
A void call cannot supply a value.

The lexer accepts `0x` or `0X` and either case of hex digits. A magnitude
above `INT_MAX` has type `unsigned int` in hexadecimal and `long` in
decimal. An explicit `u` or `U` selects `unsigned int` in either base.
Insert whitespace before a plus or minus immediately following a hex
digit `e` or `E` to keep the operator separate.

From Buildchain on an AMD64 ELF host with linker `--wrap` support, run

~~~sh
MD_CORE=../Core-cc65 python3 -B compiler/test_style.py --core ../Core
~~~

The [host test](test_style.py) keeps the original client through the
first clear and appends a test return. It checks the exact initialized
screen and cell pointers, ink `0xaabbcc` and paper `0x101020`. The wrapper
receives a different screen above 4 GiB with the cursor visible. Both calls forward
to Core's real TUI. Each must hide the cursor and write a space and both
colors to all 2,000 cells. The test compares CC's assembly with a separate
C build and exercises pointer truncation, wrong colors and a wrong return.

The [Q35 harness](q35_headers.py) asks guest CC and AS for both callers
and checks the COFF against the host-tested objects. For the wrapper,
the existing host reference link supplies an assembly entry and callee.
The entry reserves 32 bytes and passes their address. The callee expects
that address in RDI and `0x00abcdef00123456` in RSI. It counts the call
and leaves −2 in RAX. The wrapper must still return **73**. The harness
retains the assembly and executable through eight refusals, reruns the
saved image and compares the retry through the link. See `headers.style`.
The native TUI library link and full CHARMAP run remain open.

## Request ordinary program objects

The Monitor gives CC one source stream and no arguments. To build an
object for a counted link, start each source at byte zero with the exact
line `#pragma megados role program`. Use one space between words and end
the line with LF, CRLF or CR. The request counts toward the shared
[source and assembly workspace](#compile-beyond-8-kib). The directive
is private to this compiler experiment. No role list or privileged role is
supported. An unframed counted stream retains this exact request path; named
and header-framed sources use the preprocessing subset below.

Save the [two arithmetic inputs](ordinary.py) separately. Here is `A.C`.

```c
#pragma megados role program
long helper(long);
long program_main(void) { return 1 + helper(40); }
```

Here is `H.C`.

```c
#pragma megados role program
long helper(long x) { return x + 1; }
```

CC emits `.role program` before `.text`. Those 14 bytes count against
the assembly limit. [AS](../experiments/as/README.md#assembling-ordinary-program-objects)
checks the instructions and supplies the 32-byte ordinary ABI record.
An unmarked source keeps its original assembly and the legacy AS marker.
Keep that path for the reviewed seeds. A misplaced, repeated or malformed
request fails before CC writes assembly. Diagnostic offsets still count
from the first source byte.

For a manual run, build NATIVE with the reviewed tools as below. Keep
NATIVE and replace the seed AS and LD with the [ordinary AS and LD](../README.md#build-the-assembler)
from this checkout. Start with exactly five complete buffers, `NATIVE`,
`AS`, `LD`, `A.C` and `H.C`. Save anything else you need before dropping
all extra buffers. The sequence uses all 16 monitor slots, with
`create LOG 512` taking the last one.

Collect the two objects with
[Core's private collection command](https://github.com/Mega-DOS/Core/blob/de52aabbdefd973c2805b44f93e44e19fb45323e/monitor/docs/operator.md#collect-guest-objects-for-ld).
Check each exit before continuing.

```text
create A.S 264
create A.CL 512
create A.O 241
create A.AL 512
run NATIVE A.C A.S A.CL
run AS A.S A.O A.AL
create H.S 252
create H.CL 512
create H.O 196
create H.AL 512
run NATIVE H.C H.S H.CL
run AS H.S H.O H.AL
create PACK 453
objects PACK A.O H.O
create GOOD 1024
create LOG 512
run LD PACK GOOD LOG
run GOOD
```

Expect **42**. The caller's REL32 at `.text+30` names the undefined
external `helper`. LD places the shorter helper at offset 12 and the
caller at 56. The displacement is 12 − (56 + 30 + 4) = −78. Each function
uses 32 stack bytes including its return address and saved RBP.
The [host checks](test_compiler.py) compare both full objects and the
linked PE with independent byte expectations. They also reject a legacy
object at either position.

To change the answer, keep A.O, H.O and GOOD. Free the temporary assembly,
log and collection buffers. Compile and assemble a fresh copy of H.C with
`x + 2` into new destinations. Collect A.O and the new helper, then link
to a fresh program. Expect **43** and check that GOOD still returns 42.
This direct link is separate from the reference link used by
`compiler-q35`. The Core acceptance suite belongs to
[Core #92](https://github.com/Mega-DOS/Core/issues/92).

## Assemble the compiler source

Edit the parts selected by the literal includes in [cc.c](cc.c). They form
one translation unit. The include tree is the only selection and order plan;
there is no parallel manifest of names or byte counts.
The original [source split](https://github.com/Mega-DOS/Buildchain/issues/27)
reproduced the earlier 21,763-byte compiler exactly. The
[typed IR change](https://github.com/Mega-DOS/Buildchain/issues/28) has its
own source and instruction identities. Keep the Core two-source control
on its published compiler revision.

| Part | Responsibility |
| --- | --- |
| [preamble](parts/preamble.inc) | Fixed-width aliases and source identity |
| [limits](parts/limits.inc) | Fixed Stage 0 capacities |
| [state](parts/state.inc) | Translation ownership and fixed Stage 0 backing |
| [streamhead](parts/streamhead.inc) | Stream grants, first failure and workspace arithmetic |
| [put](parts/put.inc) | Fixed Stage 0 assembly and diagnostic capacity checks |
| [streams](parts/streams.inc) | Text, decimal and diagnostic staging |
| [tokens](parts/tokens.inc) | Physical source offsets, comments, numbers and names |
| [headerfixed](parts/headerfixed.inc) | Fixed Stage 0 file-table layout and nine-row backing |
| [headers](parts/headers.inc) | Supplied files, saved positions and header diagnostics |
| [preprocessorfixed](parts/preprocessorfixed.inc) | Fixed Stage 0 packed 16-bit preprocessing offsets |
| [preprocessor](parts/preprocessor.inc) | Active groups, directives and object-like macro replacement |
| [names](parts/names.inc) | Signature storage, counted spellings, reserved words and lookup |
| [integers](parts/integers.inc) | LP64 promotions, common type, type spelling and integer typedefs |
| [nodes](parts/nodes.inc) | Function storage, typed operations, byte locations and conversions |
| [records](parts/records.inc) | Named structures, member types, checked layout and constant queries |
| [enumfixed](parts/enumfixed.inc) | Fixed Stage 0 enumerator lookup and packed values |
| [enumcommon](parts/enumcommon.inc) | Shared enumeration parsing and conflict checks |
| [enumstore](parts/enumstore.inc) | Fixed Stage 0 offset and value packing |
| [enumtail](parts/enumtail.inc) | Shared enumeration completion and function result types |
| [locals](parts/locals.inc) | Fixed slots, definite assignment and constant byte indices |
| [storage](parts/storage.inc) | Static record objects, array addresses and direct field operations |
| [parameters](parts/parameters.inc) | Signature types, named parameters and checked operands |
| [statements](parts/statements.inc) | Local declarations, stores, loops and guarded returns |
| [parser](parts/parser.inc) | Expressions, declarations and definitions |
| [amd64](parts/amd64.inc) | Register widths, stack slots and expression lowering |
| [functions](parts/functions.inc) | Call reports, exported labels and function frames |
| [translate](parts/translate.inc) | Role request, translation loop and stream entry |

The ordinary host entry [cc.c](cc.c) selects the parts with literal C
includes. The hosted path swaps only the
[capacity](host_limits.h), [translation backing](host_state.h),
[diagnostic capacity](host_put.h), [file table](host_headers.h),
[wide preprocessing state](host_preprocessor.h), [wide enum](host_enum.h) and
[wide enum storage](host_enumstore.h) adapters. It gives the same
implementation larger bounded arrays; it does not join, preprocess or
partition a user translation. Clang's dependency output supplies the exact
hosted include inventory recorded in `support_sources`; the driver has no
second hand-maintained part list. The [Linux adapter](linux_cc.c) also binds
named file acquisition to these parts. The next direct build takes an included
part edit without changing a digest, length or ordered-source manifest. The
public stream test ([test_source_entry.py](test_source_entry.py)) verifies that
an included part edit changes host compiler output.

Build and exercise the ordinary entry without joining source parts:

```sh
make compiler-host
.build/compiler-host/CC 32768 4096 < compiler/witness.c > .build/compiler-host/witness.s 2> .build/compiler-host/witness.log
make test-compiler-entry
CLANG=/path/to/clang make compiler-host test-compiler-entry
```

`compiler-host` uses `CLANG` (default `clang`) with C23, warnings as errors
and optimization enabled. It disables default Clang configuration and removes
`CCC_OVERRIDE_OPTIONS` plus the C-family include-search variables from the
child environment. The Stage 0 preparation and Linux bootstrap/runtime use
the same isolation while retaining the explicitly selected `CLANG`. Each part
edit is included by the next direct build. The focused test builds from a
private copy and confirms the changed output and rejects an ambient replacement
for a missing checked-out part.

Pass `--source` after the two stream capacities to have CC open a named
file. A quoted header searches the directory of the path selected for
its including file. Each traversal can select a different path to a cached
header. Cached bytes, `#pragma once` and cycle checks use the file's device
and inode. Repeat `-I DIR` to add search roots in argument order. Angle includes start
with those roots. The Linux driver forwards its own `-I` options to CC.

```sh
.build/compiler-host/CC 32768 8192 --source compiler/witness.c
python3 -B compiler/linux.py -I path/to/headers -o .build/compiler-linux/program path/to/root.c
```

CC acquires each header when it reaches the directive, including after an
earlier function has emitted assembly. The [Linux tests](test_linux.py)
compile from a different directory, change a late sibling header, and
check that a missing header leaves the saved executable runnable. Named
input currently shares the eight-header, 32-visit and workspace limits
with counted input in the fixed adapter. Hosted CC retains 31 headers plus
the root and stores source offsets in 64-bit rows. Named diagnostics report
the selected originating path
and one-based physical line. CRLF counts as one line boundary. Counted Stage 0
input retains its 4,096-byte staged log, byte and supplied-header diagnostic
format. Named host invocations grant 8,192 log bytes so one legal `PATH_MAX`
path plus the line and reason remains complete.

### Select guarded declarations

Named Linux input and header-framed counted input recognize object-like
`#define` and `#undef`, plus nested `#ifdef`, `#ifndef`, `#else` and `#endif`.
The preprocessor sits at the token-stream interface: callers receive active,
expanded tokens while directive tokens and skipped bytes remain private.
Directives and included-file ends still occur between complete top-level
declarations; replacement applies wherever the parser asks for its next token.
An inactive group never opens an include, changes a macro
or diagnoses an otherwise unsupported directive. Conditional groups must
close in the physical file that opened them.

Names use token boundaries. Comments are trivia, and quoted or angle header
names remain literal. An active replacement list is tokenized when it is
defined, so an invalid token or unterminated comment is rejected even if that
macro is never expanded. Replacement lists are original source slices and are
rescanned, so one object-like macro can name another. An expanding macro is
disabled during its own rescan; at most 16 replacement lists may be active.
Each translation can retain 64 distinct macro names and nest 16 conditional
groups. Repeated guarded inclusion shares the translation's macro state.
Active unsupported directives fail at their physical `#`; named diagnostics
give the selected path and one-based line. `make test-compiler-preprocessor`
builds two configurations through the ordinary Linux command, executes both
answers independently, and checks nested failures, preserved output and retry.
Ordinary token trivia carries line-head state through multiline block comments,
so a following directive remains line-leading after LF, CRLF or lone CR.

This is deliberately not a complete C23 preprocessor. Function-like and
variadic macros, arguments, `#` and `##`, `defined`, `#if` expressions,
`#elif`, predefined macros, macro-expanded include names, `_Pragma`, `#line`,
`#error`, `#warning`, trigraphs, universal character names and line splicing
remain unsupported. Identical active macro redefinitions are also refused;
use `#undef` before a new definition. String and character literals remain a
parser gap even though literal header spellings and skipped quoted text are
kept out of macro replacement. Directives within a declaration or function
definition are another remaining preprocessing gap. A block comment used as
directive trivia or replacement text must close on the same physical line.

### Preprocess the complete compiler tree

Select `-E` to make hosted production CC write the active preprocessing-token
stream instead of parsing and lowering it. Start at the real entry: CC itself
opens each literal include in directive order, carries one macro and conditional
state through the complete closure, and preserves physical paths and lines in
diagnostics. Clang dependency output is used only to inventory the compiler
binary's bootstrap inputs; it never supplies a target include, target order or
preprocessed byte.

```sh
python3 -B compiler/linux.py -E -o .build/compiler-linux/cc.i compiler/cc.c
clang --no-default-config -std=c23 -Wall -Wextra -Werror \
  -fsyntax-only .build/compiler-linux/cc.i
make test-compiler-full-preprocess
```

The output contains each active token's original bytes with one safe space
between tokens and one final LF. It is normalized token text, not a whitespace
or comment-preserving copy. `report.json` records acquired headers in their
independently observed order and at their production-CC workspace offsets,
the root-plus-header row count, source and output
bytes, and their peak simultaneous workspace charge. The hosted adapter uses
64-bit preprocessing offsets and 32 file rows; the fixed Stage 0 adapter keeps
its packed 16-bit offsets and nine rows. Exact `--assembly-limit` and
`--diagnostic-limit` values succeed, while a one-byte-short destination leaves
the previous output untouched and can be retried.

No target predefined macros are injected, so preprocessing `cc.c` deliberately
selects its fixed branch; selecting the hosted target branch belongs to the
future predefined-macro interface. Ordinary compilation uses the same
`next`, directive and `source_header` path directly and neither creates nor
rereads a `.i` file. The optional consumer recognizes preprocessing numbers
starting with a digit or `.` plus a digit, exponent signs and C23 digit
separators. It keeps `L`, `u`, `U` and `u8` character and string prefixes in
the same token and applies maximal munch to C punctuators. Safe separators keep
originally separate operators from merging. These token forms do not expand
the ordinary compiler parser's language; universal character names and line
splicing remain unsupported.

Stage 0 and Q35 still need one self-contained source stream. The focused
entry commands above are for routine host inspection and part-edit checks.
Run `make test-compiler MD_CORE=../Core-cc65` for the full bridge and
migration qualification. Run `make compiler-stage0-source` to inspect
`.build/compiler/stage0.c`. The narrowly scoped
[compatibility preparation](stage0_source.py) invokes
`CLANG --no-default-config -std=c23 -E -P -nostdinc` on `cc.c`; Python does not
select, order or join compiler parts. It retains the explicit `CLANG` selection
but removes the Clang argument override and ambient C-family include-search
variables, so only the checked-out literal include tree can satisfy a part. It
writes a temporary file, reads it back and replaces the previous output only
on success. [Fault tests](test_stage0_source.py) cover a missing or rejected
include, hostile ambient include paths and overrides, included edits, failed
writes and retry.
The Stage 0 host test feeds the compatibility source generated from the real
entry to the reviewed seed and pins its assembly. Ordinary Linux builds never
save or reread this preprocessed text.

```sh
make compiler-stage0-source
wc -c .build/compiler/stage0.c
shasum -a 256 .build/compiler/stage0.c
```

The Clang 23.1.8 reference result is 64,784 bytes with SHA-256
`f4e7cba6904cec5fd8962c95606d09b307379719e11ef56da532f82c06af0de8`.
Whitespace can identify another host preprocessor without changing the
compiler product; the report records the exact source identity. On Q35 the
host uploads the completed stream once. The guest receives one 64 KiB
page-rounded source buffer. This test does not run a guest preprocessor.

Stage 0 uses 478,907 of 507,904 arena bytes for the reference source and 414,123
assembly bytes. AS produces 99,597 bytes and LD produces an 80,896-byte
compiler. The [stack proof](compiler_stack.py) remains tied to that
exact instruction stream. The static bound is 4,080 bytes.

### Qualify a deliberate source change

Review the edited part and its literal include in `cc.c`. Inspect the
host-preprocessed compatibility input and keep the old release for comparison.
Rebuild with the reviewed seeds, measure workspace and examine the new
assembly and program. Recheck the recursion guards, frames and trace
addresses before changing any instruction identities. Repeat the host
and both Q35 checks, including ordinary and legacy objects, refusals,
the two-source call and the CHARMAP helper. Existing consumers stay on
their published revisions until separately qualified.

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
git -C ../Core switch --detach 24ec61fa46941c7dbd547f635877763c8ce6daed
git clone --no-checkout https://github.com/Mega-DOS/Buildchain.git ../Buildchain-reviewed
git -C ../Buildchain-reviewed switch --detach 9ab82c03c4db6270562156b416c1a30329f31939
```

[Set up QEMU and the pinned firmware in the running Core checkout](https://github.com/Mega-DOS/Core/blob/24ec61fa46941c7dbd547f635877763c8ce6daed/docs/test/toolchain.md#run-the-qualification).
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
[QEMU 11.2.0 profile](https://github.com/Mega-DOS/Core/blob/24ec61fa46941c7dbd547f635877763c8ce6daed/docs/test/toolchain.md#select-the-emulator).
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
`external_boundaries`, `layout_helper` and `compiler_stack` in the compiler report.
The observer requires a refusal when it tries to run the removed CC. Only
the final executable remains in the buffer inventory for the last run.

## Follow a translation

The [typed call walkthrough](ir.md) follows the ordinary caller through
all six operations, then through AS and LD. It also explains how to test
the same compiler instance after a failed translation.

1. `compile_stream` reads counted bytes or uses the named root acquired
   by the host adapter. `index_headers` bounds the main file and any
   headers supplied in the counted stream. `object_role` checks the optional
   first line before tokenization. `next` recognizes a token at its
   physical byte offset, skipping whitespace and both C comment forms.
   Lookup compares original spans. Each signature saves its own spelling.
2. `function` records the signature. `statements` and `expression`
   build typed nodes.
   `promote`, `common` and `convert` determine conversions before lowering,
   including conversions on both conditional arms, arguments and returns.
   For these LP64 ranks a wider signed type represents every value of a
   narrower unsigned type. Types of the same width and different rank
   will need an explicit rank and range rule when long long arrives.
3. `generate` takes the finished function IR and emits each export at
   its definition. It records source calls, result and argument ABI
   classes, frame size and helper count in the diagnostic stream.
   `lower` emits symbolic System V AMD64 assembly. Each pending operand
   has a fixed slot.
   Saving RBP after the return address aligns RSP. The allocation is a
   multiple of 16 bytes and no function uses the red zone.
4. `release_function` returns the IR slots even on a failed parse or
   emission. `release_translation` resets the unit on every stream exit.
   Assembly stays private until the translation succeeds. A later delivery failure leaves
   an incomplete monitor buffer. The [experimental ABI marker](../experiments/as/README.md)
   comes from the existing assembler.

| Resource | Current bound |
| --- | ---: |
| Source plus assembly | 40,960 bytes, at most 32,768 for assembly |
| Diagnostic and evidence stream staging | 4,096 bytes |
| Supplied headers | 8, at most 32 visits, 63 bytes per key |
| Integer typedef names | 16 |
| Structure and enum tags together | 16 per translation |
| Structure fields and enum constants | 64 of each per translation |
| Static record objects including arrays | 16, with 786,432 bytes of BSS including padding |
| Identifier | 31 bytes |
| Decimal or hexadecimal literal magnitude | 4,294,967,295 |
| Distinct function signatures, including the entry | 31 |
| IR per function, including statement rows | 127 nodes |
| Parameters per signature | 5 |
| Fixed local slots, including all parameters | 8 |
| Nested expression and lowering calls | 24 each |

There is no heap. The log records input and output bytes and the largest
IR used by one function. The guest report records per-command timings,
reserved frames, buffer use, PE stack requests, static call depth in bytes
for the programs and final recovery. The [compiler stack check](#measure-the-compiler-stack)
also reads RSP independently during two translations.

The paired [limit tests](external.py) fill the shared workspace, reach
the assembly ceiling and fill the signature and IR tables, then exceed
each bound by one. Nested calls reach the parser's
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

## Compile beyond 8 KiB

[Buildchain #29](https://github.com/Mega-DOS/Buildchain/issues/29) shares
the former 8 KiB source and 32 KiB assembly arrays. The [reader](parts/translate.inc)
keeps the input at the start of a 40 KiB byte array. The
[emitter](parts/streams.inc) stages bytes downward from index 40,959
and drains them in emission order. A named header can grow the source
upward while the two live ranges still fit. Source offsets stay stable.
The two ranges can meet exactly, with no terminator or alignment gap.

The compiler maintainer uses **8,192 source bytes** as a trial planning
target. The [observer](q35_workspace.py) flags a positive difference for
review after execution. The compiler never consults that target.
For example, the 11,089-byte input exceeds it by 2,897 bytes and still
leaves 6,989 bytes in the shared array. Review whether larger projects
need a different estimate before changing the allocation.

The [generator](workspace.py) sums 12 file sizes per directory. File
number `i`, starting at zero, contributes `100000 + 4093*i` bytes.
The expected total is the file count times the mean of the first and
last sizes. Eight directories give 96 files, twelve give 144. Moving
the first token with leading spaces puts the final brace at each of
three adjacent offsets. The larger twelve-directory input has no
padding. The exact-fit case moves those same tokens again.

| Source bytes | Difference | Assembly | Shared bytes left | Expected exit |
| ---: | ---: | ---: | ---: | ---: |
| 8,191 | −1 | 15,262 | 17,507 | 28,264,080 |
| 8,192 | 0 | 15,262 | 17,506 | 28,264,080 |
| 8,193 | +1 | 15,262 | 17,505 | 28,264,080 |
| 11,089 | +2,897 | 22,882 | 6,989 | 56,541,528 |
| 18,078 | +9,886 | 22,882 | 0 | 56,541,528 |

Run the [host and Q35 commands](#reproduce-the-checks). The host checks
the constants, calls, Clang result and interpreted assembly. Each Q35
run checks the direct call graph and stack slots, then uses the reviewed
AS and LD on the original guest buffers. Equivalent cases must have
identical assembly, object and executable. The unmarked inputs use the
seed tools' single-object path. A separate guest translation requests the
ordinary role and must add exactly the directive. The host checks the
ordinary two-source link and rejection of legacy objects in both orders.
A comment with 8 KiB of content and a CRLF before the ordinary caller
move the reported `helper` call to physical byte 8,283. Changing the
last brace at byte 8,192, the last directory's literal at 10,800 or the
call to that directory at 11,072 must identify that exact byte.

**Failure and retry.** A further source byte at exact fit crowds out
the last staged byte. Expect `byte 18079 - workspace full` and no assembly.
With 40,961 input bytes the reader stops at byte 40,960. A 22,881-byte
destination at exact fit receives the incomplete prefix and
`byte 18078 - output full`. The monitor refuses SAVE and AS on incomplete
buffers. Keep the earlier assembly and executable alive, compare both
after the failures, execute the saved program again and rebuild into fresh
buffers. Require the same assembly, log, object, executable and exit.

The guard checks the prefix before subtraction and the request before
addition. The assembly ceiling bounds `used + 1`. A counted byte stream
cannot reach a wrapping cursor. The [host probe](check_ir.c) injects
`UINT_MAX` directly and verifies that a rejected append leaves the
cursor and first byte untouched before retry. Both engines also reject
the decimal literal 4,294,967,296 at its original offset in the last
directory. See [storage costs](ir.md#cost) for the other live allocations.

Use `workspace` in the report for the target, measured page peak,
ordinary translation and refusals. Each `builds` key beginning with
`workspace/` records the source delta, review flag, spare bytes, stack
and product identities. The `commands` entries give the simultaneous
charge for each launch. The monitor has no swap service. These
single-process runs exercise the compiler on one CPU in 128 MiB.
The interactive editor and background build remain a separate test.

## Measure the compiler stack

The 48-byte measurement above belongs to the generated caller and its
reference helper. **NATIVE itself has a 4,080-byte bound** on the deep input
below. Its normal executable reserves and commits 16 KiB.

### Count the frames

[The host check](compiler_stack.py) reads the actual assembly emitted by
Stage 0 CC. It counts eight bytes for each return address, eight for each
saved frame pointer and the fixed allocation in each prologue. The stream
entry saves RBX and allocates 32 bytes. Its stream stubs need only a return
address. Interrupt handlers run on a separate kernel stack.

The 74,022-byte code section starts at 0x40001000. The first instruction
of `expression` is at 0x4000EA7D. The splice check uses a 32-byte frame
and finishes before recursive parsing. The `fits` leaf charges 48 bytes,
including its return slot and saved RBP. The counted reader and emitter
check capacity before claiming a workspace byte.

The proof is specific to this ordinary compiler. Both `expression` and
`lower` increment the shared depth before descending and decrement it
before returning. Parsing finishes before lowering begins. At depth 24 the
next activation can call `fail` or return immediately. Its own frame still
counts. The checker follows direct calls, taking the deepest child at each
step and accounting for that final refusal path.

| Deepest successful path | Bytes |
| --- | ---: |
| Entry, `stream_main`, `compile_stream`, `translate`, `function` | 48 + 32 + 48 + 48 + 128 |
| `statements` | 80 |
| 24 pairs of `expression` and `atom` | 24 × (80 + 64) |
| `pair_literal`, `need`, `next`, `raw_next`, `hexadecimal`, `peek` | 48 + 32 + 48 + 32 + 48 + 32 |
| **Total** | **4,080** |

The argument conversion path from `atom` is also bounded by 192 bytes.
`argument`, `convert`, `node` and `fail` cost 48 + 48 + 64 + 32.
List construction starts only after conversion returns.
For a compound literal, `pair_literal` costs 48 bytes. Its tag comparison
costs another 144 through `same`, `span` and a character test. Its longest
token path costs 192 through `need`, `next`, `raw_next`, `hexadecimal` and
`peek`.
The innermost `layout_query` has the same 64-byte frame as `atom`.
Its `find_tag` and `find_field` calls each cost 48 bytes, like `lookup`
and `enumerator`. The address and field parsers each cost 64 bytes and
run separately from `atom`. Looking up an object costs 48 bytes.
These paths reach the same bound. The host accepts this byte budget
and refuses 4,079. A separate synthetic
caller and leaf fit exactly 16,384 bytes and exceed the budget at 16,400.
Both cases run in `make test-compiler`. On Q35, Core's independent fixed-frame
checker also rejects a slot one byte below the allocation. The stack check
pins the compiler assembly and executable digests. When either changes,
review the frame rules, depth guards, runtime and trace addresses before
updating the expected identities.

### Observe the guest

[The Q35 observer](q35_stack.py) enables QEMU CPU logging without block
chaining for just two runs of the original NATIVE. It restricts the log to
the compiler's code. The successful input declares a supported two-word
record argument and returns `f((struct stack_pair){0x1,0x2})` wrapped in 23
pairs of parentheses. The first `expression` receives control 392 bytes
below the initial stack top. Each nested call arrives another 144 bytes
lower. The 24th reaches the pair literal and hexadecimal scanner, observing
the 4,080-byte static bound. The refusal control retains `long f(void);` and
wraps `f()` in 24 pairs. It produces `byte 68 - nesting limit` and no usable
assembly. Expect 4,032 bytes on that run. It reaches `take`, `next`,
`raw_next`, `trivia` and `peek` (192 bytes) before refusing the next
expression.

Read `compiler.trace` at the offsets and lengths recorded under
`compiler_stack.fit` and `compiler_stack.over`. The observer checks the
entry and exit RSP, user privilege, bounds and successive call depths. It
reports the lowest RSP seen at translation-block boundaries. The successful
case must reach the independently computed upper bound. Sampling alone gives
only a lower bound. Trace lengths and sample counts can vary by run.

`samples` counts every CPU record. `entry_repeats` counts extra samples
of LD's initial CALL before the first change of PC. The raw bytes, lengths
and hashes include all of them. Only that CALL and the final INT may have
RSP at the initial top. For a repeat, both complete AMD64 dumps must agree
on all registers, flags and other fields. With `CCO=EFLAGS` the observer
allows only the value of QEMU's internal `CCD` operand to differ. The
samples alone cannot establish why the PC repeated. A later entry, a
second exit or a change in the required call depths fails the check.

### Refuse one page short

Two temporary copies of the same 80,896-byte compiler differ from the
original only in the stack reserve and commit fields. The 4 KiB TIGHT
variant leaves 16 bytes beyond the static bound and needs 39 frames,
including the image, launch record, stack and leaf table. The 8 KiB TALL
variant needs 40. The normal 16 KiB NATIVE needs 42.

Suspend the smaller compiler, hold the remaining physical frames and abort
it to return exactly 39 frames. The monitor must refuse the 40-frame launch
without changing buffer or frame ownership. The 39-frame launch then uses
the same input and destinations successfully. Release the held frames and
retry both the refused compiler and the original NATIVE. Require identical
assembly and diagnostics, unchanged input and saved output, and a second
successful execution of the earlier external-call program. The monitor's
boot-wide frame peak includes deliberate pressure. Use the per-launch
figures in `compiler_stack.pressure` for compiler costs.

## Implementation gaps

This is the first working path toward [C23](https://github.com/Mega-DOS/Design/blob/main/docs/adr/0002-restricted-c.md).
It handles ASCII input, decimal and hexadecimal integers with optional unsigned suffix,
`true`, `false`, parentheses, unary minus, logical negation, addition, subtraction,
multiplication, less-than comparisons, conditional expressions and calls
to earlier helpers.
An external prototype accepts `void` or up to five optionally named
parameters. Each can be an integer including a named enum, a complete
named record or a single pointer to plain `char` or such a record.
The `extern` keyword is optional.
Compatible declarations share a
signature. AS receives one `.extern` per referenced helper. A conflicting
declaration points to the later name. A missing or extra argument points
to the closing parenthesis, extra comma or unexpected first argument.
Only prototypes may return void or take records by value. Calls support
[void statements and two-field literals](#call-a-void-function).
Definitions require names
for all parameters. Pointer arguments preserve the tag and may add
`const` to the pointee. Literal zero can supply a null pointer.
Pointers can serve as conditions. The first four arguments can be
computed. AS can load R8 only from an immediate. For an int or long
parameter of either signedness or a named enum, CC accepts a fifth argument if parsing
produces a literal node from 0 to 2,147,483,647. This includes record
layout queries folded to a literal. CC refuses other cases before emission.
Each definition has an integer result, a final return and optional guarded returns.
[FILTER](filter.md) adds a limited form of local declaration, fixed byte
arrays, stores and non-nested loops. The entry is
`long program_main(void)`. A helper can be local with `static` or
exported from a separate translation.

Everything outside those forms remains implementation work. In particular,
general address-taking and dereference, pointer arithmetic, more integer ranks
and literal forms, shifts, division, remainder, comparisons other than `<`,
bitwise operations, logical conjunction and disjunction,
general statements and declarations, more arguments, general preprocessing,
general aggregate values, floating point and definitions after an emitted import
remain open.
Diagnostics identify the first error. Counted input uses zero-based physical
byte offsets (and supplied-header names); named Linux input uses the selected
path and one-based physical line. Broader C23 diagnostics and the later
self-build milestones remain open. The stack checks cover this Stage 0 build and the named inputs.
Future compiler builds need their own accounting.
