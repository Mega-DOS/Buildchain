# Build the first native C23 compiler on Mega-DOS

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

[Buildchain #21](https://github.com/Mega-DOS/Buildchain/issues/21) starts the
[production compiler](https://github.com/Mega-DOS/Buildchain/issues/20).
The existing [Stage 0 compiler](../experiments/ccstream/README.md) can compile
the [ordered compiler source](#assemble-the-compiler-source) in one pass. After that build we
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

### Build the compiler on AMD64 Linux

[Buildchain #41](https://github.com/Mega-DOS/Buildchain/issues/41) uses a
Clang-built named-source CC as its initial seed. That CC reads
[`selfhost.c`](selfhost.c), which selects a 4 MiB workspace, a 2 MiB assembly
stream, a 256 KiB diagnostic stream, 256 signature rows, 1,024 node rows and
128 static-object rows. The seed and the target each allow 8 MiB of
zero-filled storage. The root includes the ordinary `cc.c` and selects
its counted-source path. Install Python 3, Clang and GNU binutils first.

```sh
make compiler-selfhost
```

To run the driver directly or supply a saved named-source seed, use these
commands. Supply a seed with enough workspace, output and diagnostic capacity
for the compiler translation.

```sh
python3 -B compiler/selfhost.py build -o .build/compiler-selfhost/CC
python3 -B compiler/selfhost.py build --seed path/to/seed -o .build/compiler-selfhost/CC
```

Each attempt prints the path to a fresh sibling directory. Its `report.json`
lists tools, commands, elapsed times in nanoseconds, artifacts, SHA-256
digests and producers. The named seed saves the original root and the 30
headers it acquires during translation. It handles preprocessing directly.
The build uses neither a joined source nor an intermediate `.i` file.

The driver retains `compiler.raw.s` and adapts the role, read-only data,
BSS alignment and stack declarations for ELF. GNU AS builds `compiler.o`.
Clang builds `system.o` from the fixed
[`bootstrap_host.c`](../experiments/ld/bootstrap_host.c) stream adapter.
GNU LD links those objects through the Clang driver. The report lists
Clang dependencies and linker inputs, including selected archive members
read with GNU ar. Avoid tabs, line breaks and backslashes in paths to
Clang inputs because dependency files can lose that information.
GNU size measures sections in both the generated object and the executable.

One reference build took 3.45 seconds, including 0.24 seconds for candidate
checks. It translated 120,072 source bytes into 741,141 assembly bytes
and wrote 58,853 diagnostic bytes. It used 861,213 shared bytes, 824 peak
IR rows, 92 static objects and 167 emitted functions. The 198,256-byte
object had 4,522,748 bytes of BSS. The linked CC occupied 161,744 bytes
on disk and had 4,522,832 bytes of BSS.

Before publishing CC, the driver gives that exact candidate a counted
frame containing an original root and guarded header. The witness includes
the header twice and exits 41. Changing only the header changes the exit
status to 42. A malformed header must preserve the runnable 42 image.
Restoring the valid header must reproduce the frame, assembly, object and
executable byte for byte. The report includes the candidate path and hash,
its inputs, and each witness execution. The driver atomically publishes CC
after those checks pass. A failed translation preserves any previous CC.
Run `make test-compiler-selfhost` to exercise the full build, a saved-seed
retry, a storage-limited failure and the published compiler. This checks
one generation on Linux. Continue with the [counted-stream rebuild](#rebuild-cc-after-removing-the-seed)
to compare the next two generations.

To compile one counted-stream program with the generated CC, supply a C
root with `long stream_main(void)` and the headers it may include, keyed by
their include spelling.

```sh
python3 -B compiler/selfhost.py compile --compiler .build/compiler-selfhost/CC \
  --header value.h path/to/value.h -o .build/compiler-selfhost/witness path/to/witness.c
.build/compiler-selfhost/witness 0 0
```

The final two arguments give the program zero output and diagnostic bytes
for this status-only witness. The generated compiler reads `program.frame`
through its counted stream and performs preprocessing and translation.

### Rebuild CC after removing the seed

[Buildchain #42](https://github.com/Mega-DOS/Buildchain/issues/42) starts
with the counted-stream CC from the initial build. Each pass gets a
fresh work directory, the original files in
[`rebuild-sources.txt`](rebuild-sources.txt), one counted CC, and the fixed
Linux stream object built from
[`bootstrap_host.c`](../experiments/ld/bootstrap_host.c). The manifest
lists `selfhost.c` followed by the 30 files the ordinary hosted compiler
acquires, in the order the named CC acquired them in #41. That includes
`cc.c` as the first header.

The driver copies the original bytes into a counted frame with an entry
for each include spelling. The imported CC reads that frame on stdin and
handles preprocessing and translation. The fixed ELF adapter in
[`linux.py`](linux.py) removes the program role marker, assigns the
read-only and aligned data sections, and adds the GNU stack note. GNU AS
assembles the result. Clang drives GNU LD with the new object and the
imported stream object. The external link inputs include the host startup
objects, libraries, linker scripts, and dynamic loader. Python orchestrates
the pass, GNU size measures the ELF sections, and GNU ar identifies
individual archive members when the linker selects them.

The reference C and header bytes are from Buildchain revision
[`b78f49cc0ddaf81b580ecfd5127706f5e552407e`](https://github.com/Mega-DOS/Buildchain/tree/b78f49cc0ddaf81b580ecfd5127706f5e552407e).
Use the checkout containing the rebuild driver and record its revision and
working tree state before copying the sources. Each pass inventories the
actual source bytes even when the source directory is outside a Git checkout.

```sh
set -eu
work=$(mktemp -d)
git rev-parse HEAD >"$work/checkout-revision"
git status --porcelain=v1 >"$work/checkout-status"
initial=$(python3 -B compiler/selfhost.py build -o "$work/initial/CC")
cp "$work/initial/CC" "$work/counted-CC"
cp "$initial/system.o" "$work/system.o"
rm -r "$work/initial"

while IFS= read -r file; do
    mkdir -p "$work/sources/$(dirname "$file")"
    cp "compiler/$file" "$work/sources/$file"
done <compiler/rebuild-sources.txt

second=$(make -s compiler-rebuild REBUILD_CC="$work/counted-CC" \
    REBUILD_SOURCE_DIR="$work/sources" REBUILD_STREAM_OBJECT="$work/system.o" \
    REBUILD_OUTPUT="$work/generation-2/CC")
rm "$work/counted-CC"
third=$(make -s compiler-rebuild REBUILD_CC="$work/generation-2/CC" \
    REBUILD_SOURCE_DIR="$work/sources" REBUILD_STREAM_OBJECT="$work/system.o" \
    REBUILD_OUTPUT="$work/generation-3/CC")

for artifact in compiler.sources compiler.frame compiler.cc.log \
    compiler.raw.s compiler.elf.s compiler.o system.o image; do
    cmp "$second/$artifact" "$third/$artifact"
done
cmp "$work/generation-2/CC" "$work/generation-3/CC"
printf '%s\n' "$second/report.json" "$third/report.json"
```

Each report names and hashes the executable that translated the frame and
records the original files and offsets, assembly, objects, executable,
tool versions and hashes, link dependencies, section sizes and per-stage
times. A reference run used Clang 23.1.8 and GNU binutils 2.47.20260726.
Generation 2 took 0.63 seconds including 0.23 seconds translating CC.
Generation 3 took 0.63 seconds including 0.24 seconds translating CC.

| Artifact | Bytes | SHA-256 |
| --- | ---: | --- |
| Source frame | 120,594 | `ae4f19e0fc07c747c88c013d8f78f51fa4f5ccce07710d1eaf4400b1886ef500` |
| Raw assembly | 741,141 | `bb40220bee77235056ac6c66ade48acbff5ffcd628ea223212d8df54cb651763` |
| ELF assembly | 741,276 | `01efbec5c5b09f6f8b20b620810422825129011a1591e05a357855e8cd06f12a` |
| Compiler object | 198,256 | `7148d505175e6314faa9c8a3b431c01da6fa03ac10ccfe9c6688d079c0df9fca` |
| Stream object | 3,704 | `0a5a375a5b69332075a377fcf93998fcd836e4fb79109a0266b0481bea143723` |
| Linked CC | 161,744 | `bb9143d94b6a17b6026561ad4766166d006d76dedb2b771334dc41fd38aeefb3` |

The 120,072 original source bytes use 522 framing bytes. Translation
uses 861,735 shared bytes and 824 peak IR rows for 167 functions and
92 static objects. Its diagnostic stream is 58,853 bytes. The compiler
object has 4,522,748 bytes of BSS and the linked compiler has 4,522,832.
The assembler and linker outputs compare directly, including the GNU
build ID. Report paths, elapsed times, linker traces and filesystem metadata
vary between attempts. The executable bytes depend on the host link inputs.

Each new CC compiles and runs a guarded-header witness before the driver
atomically replaces the destination. Run `make test-compiler-rebuild` to
repeat both generations with the earlier work directories removed. The
test also runs an independent guarded program that exits 37. It edits
`full/translate.inc` and observes the new diagnostic `byte 29 - changed entry`
from the rebuilt compiler. Removing that file fails with its source path
and preserves the published CC. Restoring its original bytes in a clean
pass reproduces the original outputs and the `byte 29 - missing entry`
diagnostic.

This qualification covers the AMD64 Linux hosted subset. General declarators,
wide and floating-point types, and wider preprocessing support remain open
along with the [other implementation gaps](#implementation-gaps).
[Buildchain #43](https://github.com/Mega-DOS/Buildchain/issues/43) provides
the cross-built Mega-DOS compiler seed described next.

### Cross-build the full compiler for Mega-DOS

The guest seed is a separate PE program; it never relabels or imports the
Linux ELF image. `guest_seed.py` first admits a published generation-3 Linux
`rebuild.py` report. The report must prove that its input and output CC hashes
are the same, its guarded-header qualification and retry passed, and its
31-file `rebuild-sources.txt` closure is byte-identical to the current clean
checkout. The guest closure keeps those common compiler modules in the same
order and replaces only `selfhost.c` with `guest.c` and `host_limits.h` with
`guest_limits.h`.

The `CC_FULL_GUEST` adapter reserves 1 MiB of workspace, 768 KiB of assembly,
64 KiB of diagnostics, 256 function rows, 1,024 node rows, depth 24, 128
object rows and 8 MiB of static storage. `guest_stream.s` is a distinct target
adapter: it supplies the six counted-stream bindings (`have_input`,
`have_output`, `have_log`, `read_byte`, `write_byte`, `write_log_byte`) and a
256 KiB stack without changing FILTER's shared 16 KiB `stream.s`. The off-box
link contains exactly Core's checked `start.S`, generated `compiler.obj` and
`guest_stream.s`; it uses no CRT or default library. `start` calls
`program_main`, which enters `stream_main`.

Use clean checkouts at these exact revisions:

- Core `72b5b7b2ce191a27493be4907e4fa178615af94f` supplies the image writer,
  checked start stub, monitor and Q35 observer.
- A separate Buildchain `9ab82c03c4db6270562156b416c1a30329f31939`
  supplies the reviewed AS and LD archives. Historical CC is deliberately not
  uploaded.
- The Linux generation-3 CC and report come from the same clean Buildchain
  revision as `guest_seed.py`. Run the two-generation repeat above after the
  final checkout is clean.

With `linux_cc=$work/generation-3/CC` and `linux_report=$third/report.json`
from the repeat above, build the PE seed. The command prints the private audit
directory; keep its `report.json` with the published image.

```sh
seed=$(make -s compiler-guest CORE=../Core \
  GUEST_LINUX_CC="$linux_cc" GUEST_LINUX_REPORT="$linux_report" \
  GUEST_CC=.build/compiler-guest/CC.EXE)
make test-compiler-guest
```

The report records the Linux fixed-point report identity, exact source frame,
Clang/LLD paths, versions, hashes and arguments, Core module identities,
pre/post adapter hashes, three admitted COFF objects, PE entry/sections/BSS,
and the 256 KiB reserve and commit. A reference build produced a 119,877-byte
source frame, 737,171-byte raw assembly, 166,515-byte compiler object and
142,336-byte PE. Its `.data` section has a 1,180,960-byte virtual extent.

Run the guest observer once per engine. `STAGE0` must name the clean reviewed
seed checkout; `GUEST_CC_REPORT` is `$seed/report.json`. Each fresh boot starts
with exactly `GUESTCC`, `AS` and `LD`.

```sh
make compiler-guest-q35 CORE=../Core STAGE0=../Buildchain-seed \
  GUEST_CC=.build/compiler-guest/CC.EXE GUEST_CC_REPORT="$seed/report.json" \
  GUEST_EVIDENCE=../evidence/qemu10 \
  COMPILER_GUEST_ARGS='--engine-profile qemu10'
make compiler-guest-q35 CORE=../Core STAGE0=../Buildchain-seed \
  GUEST_CC=.build/compiler-guest/CC.EXE GUEST_CC_REPORT="$seed/report.json" \
  GUEST_EVIDENCE=../evidence/qemu11 \
  COMPILER_GUEST_ARGS='--engine-profile qemu11'
make compare-compiler-guest \
  GUEST_QEMU10_REPORT=../evidence/qemu10/compiler-guest-DIR/report.json \
  GUEST_QEMU11_REPORT=../evidence/qemu11/compiler-guest-DIR/report.json
```

On box, the new CC compiles the exact `root.c`/`answer.h` include witness from
the Linux checks. Guest AS and LD assemble and link that untouched legacy
assembly; changing only `answer.h` changes exit 41 to 42 while the 41 program
remains runnable. The observer then proves an exact missing-header diagnostic,
a one-byte-short exact assembly prefix, preservation of both programs and all
three tools, and a retry whose frame, log, assembly, object and image match the
first build. Reports split immutable `seed` inputs from `guest_results`, record
per-command time, peak buffer bytes, compiler reservation frames and final
frame ownership. One QEMU 10 reference used 290,816 peak buffer bytes, 390
compiler reservation frames and 14,748 ms.

This updates the native-tools route: the Linux fixed point cross-builds one
full guest CC; that CC plus pinned guest AS/LD proves an original named-source
program on Q35. It does not claim on-box compiler reproduction. The full
compiler's 737 KiB assembly, large object/image buffers and role-aware tool
path require the capacity work owned by Buildchain #44. Rebuilding AS and LD,
and removing those two imported seeds, remain separate later steps.

### Build the compiler-capacity guest tools

The default `AS.EXE` and `LD.EXE` profiles remain unchanged. The production
compiler route opts into distinct images and records every selected definition
in their manifests:

```sh
make compiler-tools MD_CORE=../Core-cc65
make test-compiler-tools MD_CORE=../Core-cc65
```

The products are `.build/compiler-as/COMPILER-AS.EXE` and
`.build/compiler-ld/COMPILER-LD.EXE`, each beside its own `manifest.json`.
Upload them to the guest as `AS` and `LD`; their on-box stream interface is
unchanged. `AS` accepts one counted input stream containing at most 1 MiB of
assembly and writes at most a 256 KiB object. `LD` accepts either one object or
an exact `MDL0` collection of two through four objects totaling at most 256
KiB, and writes the linked image. Both retain the existing diagnostic stream,
256 KiB stack ceiling and status convention. The compiler profile permits 8
MiB of BSS; AS has 4,096 internal symbols and 8,192 fixups, and LD has 4,096
COFF symbols and 8,192 relocation sites.

The host test translates the exact `guest-sources.txt` closure, assembles the
raw compiler and `guest_stream.s` separately, frames them as `MDL0`, links the
result and validates the PE. A PE produced for the Mega-DOS launch ABI is not
executed as a Linux host program; the Q35 generation observer owns execution.

### Rebuild the compiler after removing the imported guest seed

[Buildchain #44](https://github.com/Mega-DOS/Buildchain/issues/44) performs
both compiler generations inside one fresh Mega-DOS boot. The only imported
programs are the published #43 compiler (`ICC`) and the separately named
compiler-capacity `AS` and `LD` support images above. The host constructs the
counted stream from the 31 original regular files, transports it and
`guest_stream.s`, and exports products for comparison. It does not
preprocess, translate, assemble or link either generation.

Generation 1 runs `ICC` over the 119,877-byte counted source, runs guest AS
over the compiler assembly and the stream adapter separately, asks Core to
collect those two guest objects into one `MDL0` buffer, and runs guest LD to
produce `CC1`. The observer then drops `ICC` and every intermediate and proves
that `run ICC` is refused. Generation 2 re-uploads only the original source
frame and verbatim adapter, runs the exact `CC1` image as the translator, and
produces `CC2` through the same on-box AS/collection/LD path. Its upload ledger
rejects any generated assembly, object, collection or image. The source,
diagnostics, assembly, both objects, AS logs, collection, LD log and `CC1`/
`CC2` images must match byte for byte.

Use clean Buildchain and Core checkouts. Core
`14da20c41bb1b47956a0c1d4fa9ae3805dbd0f9b` supplies the 256 KiB collector;
the imported compiler/report remain bound to Buildchain `438165f` and Core
`72b5b7b`. Rebuild the support manifests after the Buildchain checkout is
clean, because each manifest records that exact revision. `MD_CORE` selects
the separate archived image writer at
`ac82d547e7a8ab3bd1ab0c38ef29e6761cb0c3ab`; `CORE` selects the current
`14da20c` monitor and observer checkout. They are deliberately not the same.

```sh
make compiler-tools MD_CORE=../Core-cc65
make test-compiler-guest-repeat CORE=../Core

make compiler-guest-repeat-q35 CORE=../Core \
  GUEST_REPEAT_CC=path/to/43/CC.EXE \
  GUEST_REPEAT_CC_REPORT=path/to/43/report.json \
  GUEST_REPEAT_EVIDENCE=../evidence/qemu10 \
  COMPILER_GUEST_REPEAT_ARGS='--engine-profile qemu10'
make compiler-guest-repeat-q35 CORE=../Core \
  GUEST_REPEAT_CC=path/to/43/CC.EXE \
  GUEST_REPEAT_CC_REPORT=path/to/43/report.json \
  GUEST_REPEAT_EVIDENCE=../evidence/qemu11 \
  COMPILER_GUEST_REPEAT_ARGS='--engine-profile qemu11'
make compare-compiler-guest-repeat \
  GUEST_REPEAT_QEMU10_REPORT=../evidence/qemu10/compiler-repeat-DIR/report.json \
  GUEST_REPEAT_QEMU11_REPORT=../evidence/qemu11/compiler-repeat-DIR/report.json
```

After the fixed point, `CC2`, AS and LD build an independent guarded-header
program returning 37. Changing only the included header makes a retained
second program return 38 while the first still returns 37. A one-byte-short
compiler destination preserves the exact assembly prefix, reports `output
full`, leaves all tools and programs unchanged, and a clean retry reproduces
the complete 38 frame, log, assembly, object and image. The final inventory is
empty and frame ownership returns to its initial state.

Each report distinguishes the CC self-compile from its support: AS and LD are
identified Stage-0/Clang/LLD cross-builds and are not reproduced here. It
records exact tool origins, source offsets and hashes, upload allowlist,
per-stage products/times, peak buffer bytes and slots, reservation frames,
PE sections and 256 KiB compiler stack. The static stack check recognizes
only the three source-bounded recursive components and conservatively charges
all member frames for 24 expression/lowering levels and independent 16-level
scope/control guards. This is not an all-Stage-0 rebuild, Stage 1 acceptance,
or complete C23 coverage.

### Print through the compiler's text helpers

The Linux test extracts `text`, `emit` and `report` unchanged from
[`streams.inc`](parts/streams.inc), then sends their bytes through a `put`
definition compiled by production CC. That definition calls only the declared
`write_byte` and `write_log_byte` stream interface. Python checks the result;
it does not reimplement the formatting logic. The source uses the helper's
real `const char *` parameter and indexed reads, a writable local byte array,
void definitions and calls, and the helper's `i += 1` local update.
The same complete fixture goes through native AS. A second ordinary object
supplies its declared stream functions and `program_main`, so native LD must
also resolve and link the generated object without an ELF adapter.

```sh
python3 -B -m unittest \
  compiler.test_linux.LinuxChecks.test_compiler_output_helpers_emit_exact_separate_streams_and_recover
```

Standard output is exactly `[line`, LF, `quote=" slash=\stop]`. Standard
error is exactly `diagnostic`, TAB, `stream`, CR, LF. An empty string adds no
byte. The embedded zero in `"stop\0NOT-EMITTED"` terminates `text`, so the
following bytes are present in the literal but not in the output. The result
descriptor separately receives sixteen zeroes and LF.

Each string occurrence owns zero-terminated bytes in native `.rdata`. A
`leaq label(%rip)` in `.text` names it, so native AS records one `REL32` data
reference for each use and LD places the read-only section. No writable data
or absolute relocation is required. The Linux adapter changes only the
native `.rdata` section spelling to allocated ELF `.rodata`; it does not
change instructions, labels or bytes. Supported escapes are `\"`, `\\`,
`\n`, `\r`, `\t` and `\0`.

The same test refuses an integer where `const char *` is required and keeps
the saved executable runnable. It then fills an assembly destination one
byte before completion, checks that the retained prefix ends immediately
before the final LF, and repeats with the exact capacity. The successful
retry must reproduce the complete assembly and start with clean compiler
state.

### Compile the production scanner on Linux

[Buildchain #38](https://github.com/Mega-DOS/Buildchain/issues/38) extracts
the exact `peek`, `trivia`, `letter`, `digit`, `decimal_digits`,
`hexadecimal`, `next` and `word` bytes from the full
[`tokens.inc`](full/tokens.inc). Production CC compiles those functions with
a small counted-stream driver; Python checks records but does not translate or
reimplement the scanner.

```sh
python3 -B -m unittest \
  compiler.test_linux.LinuxChecks.test_production_scanner_tokens_locations_failures_and_retry
```

The hand-checked stream covers adjacent names, the maximum unsigned decimal,
`<=`, `&&`, `>>`, `==`, `!=`, line and block comments, CRLF, lone CR, LF and a
name ending exactly at end of input. Records contain exact token, physical
start/end offsets, numeric value, scalar type and line-head state. Dedicated
frames put LF, CRLF and lone CR inside a block comment after a prior token and
prove that the following `#` begins a directive line. The full compiler then
accepts and runs matching supplied-header inputs. Separate frames reject
overflow and an unterminated comment at the first byte, then scan a valid name
with the same running scanner state.

One reference translation measures 12,727 source bytes, 108,053 assembly
bytes, 120,780 shared bytes, 22 functions, 824 peak IR rows, 22 static
objects and 7,174 diagnostic bytes. The scanner and native test support
together have a fixed stack bound of 1,952 bytes.

The hosted full profile defaults to 1 MiB shared, 512 KiB assembly, 64 KiB
diagnostics, 1,024 node rows and 32 object rows. The focused test repeats at
the exact measured bounds (825 allocated node rows), refuses one fewer shared,
node, object, output and log unit, retains the fitted executable, then retries
byte-identically. The base profile remains exactly 72,519 source plus 413,938
assembly bytes, with 486,457 live, 21,447 free and a 4,032-byte stack bound.
The full profile checks 16 local slots, 786,432 bytes of zero-filled storage
and 131,072 bytes of initialized data at capacity and one unit over.

### Check the compiler source with the counted entry

[Buildchain #41](https://github.com/Mega-DOS/Buildchain/issues/41) takes the
full profile past the former byte 1,882 failure on `char request[29]`. The
compiler lays out array members and checks constant indexes. It infers
bounds from zero lists, character strings and lists of record initializers.
Record designators advance in field order. Initializers can combine strings
and zeroes, leaving gaps, padding and unmentioned fields zero-filled. A
bound can use literals, enumerators, parentheses, addition, subtraction
and multiplication within the unsigned 32-bit range.

The production parser also handles block-scope static arrays, `sizeof` on
named objects, pointer locals, compatible pointer choices and `nullptr`.
A `for` loop declares one initialized integer and increments a local with
`++i` or `i++`. Its `continue` runs the increment before testing again.
A chain of `else if` branches shares one exit. Nested controls still have
a limit of 16. A record array can use `{0}` or separately braced records.
The compiler rejects multi-value brace elision and top-level `const` record
objects, including arrays of those records. A zero for a nested aggregate
must be followed by a designator or the end of its enclosing initializer.
Static enum objects and their array elements use four-byte unsigned integers.
Ordinary and static strings accept one to three octal escape digits up to
`\377`. The escape in `"\08"` ends before the digit eight.

```sh
python3 -B -m unittest \
  compiler.test_linux.LinuxChecks.test_full_profile_counted_source_uses_the_header_inventory
```

This test sends the exact [full source](full_parts.py) through the counted
entry with 2 MiB shared space, 1 MiB output, 256 signature rows and 128 object
rows. The raw stream stops at byte 3,468 on `#ifndef CC_HOSTED`. Appending
the empty header inventory (RS, H, LF) enables directives, including
conditionals inside functions. This separate test translates all 116,896
framed bytes and emits 741,133 assembly bytes with 824 peak IR rows.

### Run the production expression parser on Linux

[Buildchain #39](https://github.com/Mega-DOS/Buildchain/issues/39) extracts the
exact production `atom`, precedence, operation and recursive `expression`
functions without counting braces. It also identifies every exact scanner,
node, record, local, storage, enum and parameter component included around the
parser. A labeled fixture adapter supplies only the smaller namespace, known
values and evaluator. Production CC scans the input and builds the typed rows;
Python independently checks their order, types, physical origins and answer.

```sh
python3 -B -m unittest \
  compiler.test_linux.LinuxChecks.test_production_expression_parser_typed_ir_failures_bounds_and_retry
```

The reference expression `flag ? twice(twice(words[1])) + box->value : 3u`
produces 16 rows in source/dependency order: local, static address, literal,
conversion, scaled address, load, conversion, two calls, record pointer,
member load, conversion, addition, literal, conversion and selection. The
result type is `unsigned long` and the result is 27. Changing only the array
index from one to zero preserves the other rows and changes the answer to 23.
The same process rejects an unknown layout tag and malformed expression at
their physical bytes, resets a consumed string label, then reproduces the
standalone serialization byte for byte. Twenty-three parenthesis levels fit;
the twenty-fourth is rejected at byte 24 without contaminating the retry.

The full compiler separately accepts a static declaration, calls through it,
and resolves a later recursive definition without emitting `.extern`. It
rejects conflicting linkage and a referenced static declaration with no
definition. Typed address rows retain their base expression, converted index
and byte scale. U8, U32 and U64 arrays and record fields use the same address
path for loads and stores; dynamic call indexes, an eight-local caller, nested
right-hand calls, neighboring records and the last-valid/first-invalid bounds
are exercised. Values and addresses are spilled before a nested call, so no
result depends on volatile RCX.

One reference fixture measures 38,550 source bytes, 278,131 assembly bytes,
316,681 shared bytes, 824 peak IR rows, 64 static objects, 69 emitted functions
and 19,406 diagnostic bytes. It needs exactly 825 node rows, 64 object rows and
73 signature rows. The tests refuse 824, 63 and 72 respectively. The exact
output, log and shared bounds are also checked one unit below, with the
fitted image retained and a byte-identical retry. At the nesting limit the
CC-generated fixed frames from `stream_main` through scanner trivia account
for 30,800 bytes.

The deterministic full composition is now 116,893 bytes with SHA-256
`7cd654cc882ab213f788edd778773e316c6883a1a2559749417e94c3389894e3`.
The base composition and its source, assembly, arena and stack identities are
unchanged. See the [profile decision and merge danger](profiles.md) before
changing either composition.

### Inspect the build

The driver prints a fresh sibling directory for each attempt. Clang builds
`CC` there from the ordinary [compiler entry](cc.c) and the
[counted stream adapter](../experiments/ld/bootstrap_host.c).
Each indexed `.source` file contains the bytes sent to that CC. Read the
unaltered `.s` and `.cc.log` files for its assembly and diagnostics.

GNU AS reads the separate `.elf.s` files. The driver removes an exact
leading `.role program` line, aligns the bases of `.bss` and `.data` to eight
bytes and appends the ELF non-executable stack note.
The program instructions, labels and compiler-supplied padding pass through
verbatim. The driver checks the compiler's diagnostic records for exactly
one selected function with no arguments. GNU LD combines the translated
objects, resolving their mutual references. GNU objcopy makes all other
program definitions local while leaving stream imports available to link.
Clang compiles [the fixed Linux entry](linux_runtime.c) and invokes the
resolved GNU linker with the system startup objects and C library. Read
`link.log` for that invocation.

`report.json` records tool paths and versions, the commands and elapsed
times in nanoseconds, every translation's compiler and input, its measured
source, assembly, shared-workspace, peak-node, function and object charges,
and byte counts and SHA-256 identities for the sources and artifacts. Its `image`
identity describes the linked candidate. The driver refuses an output path
that names an input source, including a symlink or hardlink alias. A successful
command moves the candidate to `-o` with one rename on the destination
filesystem. An existing executable retains its ordinary permission bits
on replacement. A non-executable file takes the candidate's executable mode.
The report records a rejected publication and retains the staged image.
A failed compile, link or publication leaves a saved executable runnable.
To exercise a counted short write, pass `--assembly-limit 8`. The attempt
retains the eight-byte prefix and the diagnostic. Run the saved executable
after the failure, then repeat the build with the default capacity.

One Linux reference run used `/usr/bin/clang` (Clang 23.1.8) and
`/usr/bin/as`, `/usr/bin/ld` and `/usr/bin/objcopy` (GNU binutils
2.47.20260726). The 284-byte witness produced 757 bytes of raw assembly,
a 1,040-byte assembler object, a 1,192-byte localized object and a
13,016-byte ELF executable. Clang bootstrapped the 108,136-byte full-profile
CC in 1.14 s. Translation took 1.3 ms, assembly 1.9 ms, the relocatable link
2.1 ms, localization 1.5 ms, entry compilation 638 ms, final linking
32 ms, publication under 1 ms and execution about 1 ms. The complete
build took 2.00 s. The same host built the 13,392-byte FILTER executable
in 1.36 s and ran it in about 1 ms.

### Run the compiler calculations

[The calculation source](arithmetic.c) copies the expressions that bound a
decimal digit, align a record offset and advance or inspect a packed parameter
signature. [The Linux checks](test_linux.py) supply small independent callers
and run the resulting AMD64 programs through the same production CC path.

```sh
python3 -B compiler/test_linux.py \
  LinuxChecks.test_compiler_record_offset_alignment_expressions \
  LinuxChecks.test_compiler_decimal_limit_diagnostics_and_retry \
  LinuxChecks.test_unsigned_right_shift_keeps_the_left_operand_width \
  LinuxChecks.test_compiler_packed_parameter_type_expressions
```

The alignment caller covers 0, 1, 7, 8 and 9 at an eight-byte boundary and
keeps `0x80000000u` intact. It checks that 4,294,967,288 stays aligned and
that rounding 4,294,967,289 returns the fixture's overflow sentinel of zero.
The fixture copies the production guard and omits the diagnostic call. A
separate check rounds 4,294,967,295 to a multiple of ten so unchecked wrap
would give four. The caller returns `0000000080000028`.

The generated decimal check accepts a final digit of 5 after 429496729 and
rejects 6. The compiler also accepts `4294967295u`, rejects `4294967296u` at
its first source byte, preserves the saved program after both that error and
a malformed division, and succeeds on retry. The shift caller moves the high
bit of each unsigned width to bit zero. The packed caller constructs byte
types 1, 2, 5, 8 and 10 and reads the first, third and fifth positions.
It returns `0000000000018895`.

For `/` and `%`, the usual arithmetic conversions must give `unsigned int`.
Use nonzero divisors. The nine-byte sequence `movq $0, %rdx` and `divl %ecx`
leaves the quotient in EAX. Remainder adds two bytes for `movl %edx, %eax`.
For `>>`, the promoted left operand must be unsigned. Both shifts promote
their operands separately. Use counts from zero through one less than the
promoted left operand's width. Variable shifts use CL, bitwise `&` uses
`andq`, and unsigned `>` uses `cmpq` with `seta`. The existing SysV AMD64
interface passes these arguments in RDI then RSI and results in RAX.
RCX and RDX are caller-saved temporaries. The instructions are inline and
introduce no external symbol.

On the reference Linux host, the 749-byte calculation source produces 2,689
bytes of raw assembly. Its five fixed frames are 80, 48, 16, 16 and 16 bytes,
and every function reports `helpers=0`. The [native assembly check](test_compiler.py)
in `make test-compiler` passes this assembly directly to Mega-DOS AS, which
produces a 787-byte COFF object with 468 bytes of code. The existing role,
export and INTEGER conventions remain in place for
[Buildchain #21](https://github.com/Mega-DOS/Buildchain/issues/21).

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
The sender supplies bytes in any order. It neither expands directives nor
selects declarations. There is no guest filesystem lookup, directory
grant, search path or installed standard library in this check.

Both `#include "path"` and `#include <path>` use the same case-sensitive
keys. Allow 1–63 letters, digits, underscores, dots, hyphens or slashes.
Each component must be nonempty and cannot start with a dot. Require
a directive on its own line between complete top-level declarations.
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
of typedef, macros, conditional inclusion, line splicing and general
preprocessing remain open. A parsing error inside a header gives its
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

[CC](parts/enums.inc) accepts named file-scope enums with one or more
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
is private to this compiler experiment. No general preprocessing, role
list or privileged role is supported.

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

Edit the parts in [manifest order](parts/order). They form one translation
unit. Names, file-scope declarations and comments carry across boundaries.
The original [source split](https://github.com/Mega-DOS/Buildchain/issues/27)
reproduced the earlier 21,763-byte compiler exactly. The
[typed IR change](https://github.com/Mega-DOS/Buildchain/issues/28) has its
own source and instruction identities. Keep the Core two-source control
on its published compiler revision.

That ordered stream is the independently bootstrappable base profile. The
[full manifest](full/order) explicitly interleaves behavior-changing full
modules with byte-identical shared base modules. `full_parts.py` checks the
116,893-byte identity recorded above. [`cc.c`](cc.c) has one selection seam:
its ordinary
build includes `profile_base.h`, while `CC_HOSTED` includes `profile_full.h`
and the bounded host adapters. `CC_FULL_GUEST` includes the same full modules
with the separately bounded Mega-DOS adapter described above. The profiles
share headers, names,
integer rules, enumerations, parameter rules and translation ownership; their
paired IR, storage, control and AMD64 modules obey the contract in
[`profiles.md`](profiles.md).

| Part | Responsibility |
| --- | --- |
| [streams](parts/streams.inc) | Limits, shared state, diagnostics and byte output |
| [tokens](parts/tokens.inc) | Physical source offsets, comments, numbers and names |
| [headers](parts/headers.inc) | Supplied files, directive processing, saved positions and diagnostics |
| [names](parts/names.inc) | Signature storage, counted spellings, reserved words and lookup |
| [integers](parts/integers.inc) | LP64 promotions, common type, type spelling and integer typedefs |
| [nodes](parts/nodes.inc) | Function storage, typed operations, byte locations and conversions |
| [records](parts/records.inc) | Named structures, member types, checked layout and constant queries |
| [enums](parts/enums.inc) | Named enumerations, integer constants and function result types |
| [locals](parts/locals.inc) | Fixed slots, definite assignment and constant byte indices |
| [storage](parts/storage.inc) | Static record objects, array addresses and direct field operations |
| [parameters](parts/parameters.inc) | Signature types, named parameters and checked operands |
| [statements](parts/statements.inc) | Local declarations, stores, loops and guarded returns |
| [parser](parts/parser.inc) | Expressions, declarations and definitions |
| [amd64](parts/amd64.inc) | Register widths, stack slots and expression lowering |
| [functions](parts/functions.inc) | Call reports, exported labels and function frames |
| [translate](parts/translate.inc) | Role request, translation loop and stream entry |

The ordinary host entry is [cc.c](cc.c). Its one conditional selects
`profile_base.h` or `profile_full.h`; each profile lists literal C includes in
manifest order. Compile it directly for routine base inspection. Linux defines
`CC_HOSTED` and selects the full profile plus explicit capacities. The public
stream test ([test_source_entry.py](test_source_entry.py)) checks both manifests,
proves an included edit changes each build, admits the full guest profile, and
requires byte-identical assembly and diagnostics for a shared language corpus.

Build and exercise the ordinary entry without joining source parts:

```sh
make compiler-host
.build/compiler-host/CC 32768 4096 < compiler/witness.c > .build/compiler-host/witness.s 2> .build/compiler-host/witness.log
make test-compiler-entry
CLANG=/path/to/clang make compiler-host test-compiler-entry
```

`compiler-host` uses `CLANG` (default `clang`) with C23, warnings as errors
and optimization enabled. Each part edit is included by the next direct
build. The focused test builds from a private copy and confirms the changed
output.

Stage 0 and Q35 still need one self-contained source stream. The focused
entry commands above are for routine host inspection and part-edit checks.
Run `make test-compiler MD_CORE=../Core-cc65` for the full bridge and
migration qualification, including the pinned Stage 0 build. Run
`make compiler-source` to inspect `.build/compiler/cc.c`. The narrowly scoped
[compatibility bridge](source_parts.py) checks the release inputs, writes a
temporary file, reads it back and replaces the previous output only on
success. [Fault tests](test_source_parts.py) cover omissions, duplicates,
wrong order, changed bytes, failed writes and retry. The Stage 0 host tests
and `make compiler-q35` reconstruct fresh bytes themselves.

For the Stage 0 bridge, read the 272-byte ASCII manifest, bounded at 1 KiB.
Each LF-terminated line contains a leaf name, one space and its decimal byte
count. Require unique names and the stated lengths. Copy the parts in that
order into one new destination. Check each end of input and append **no
separator**. Blank lines belong to the parts. No preprocessor, directory
sorting or newline conversion participates. Verify the total length and
SHA-256 before giving the stream to Stage 0. Check the result independently
against the identity below.

```sh
make compiler-source
wc -c .build/compiler/cc.c
shasum -a 256 .build/compiler/cc.c
```

The result is 72,519 bytes with SHA-256
`4ccf4204fb73b622a47ef712f68c06ffd915ee78354bf90a363ebbf6b6da4f5b`.
The largest part is 9,829 bytes. The host holds the parts and joined
bytes together during assembly, 145,038 payload bytes plus metadata and
interpreter overhead. During file publication the new copy needs 72,519
bytes beside any retained output. A streaming implementation can fill the
destination directly with a bounded copy buffer. On Q35 the host uploads
the checked stream once. The guest receives eighteen 4 KiB pages for the
source buffer. This test does not run a guest file collector.

Stage 0 uses 486,457 of 507,904 arena bytes for the source and 413,938
assembly bytes. AS produces 99,842 bytes and LD produces an 80,384-byte
compiler. The [stack proof](compiler_stack.py) remains tied to that
exact instruction stream. The static bound remains 4,032 bytes.

### Qualify a deliberate source change

Review the edited parts and update their counts in `parts/order`. Inspect
the complete byte diff against the previous release before updating the
size and digest in `source_parts.py`. Keep the old release for comparison.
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

1. `compile_stream` reads counted bytes. `index_headers` bounds the main
   file and any supplied headers. `object_role` checks the optional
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
   classes, frame size and helper count in the diagnostic stream. A void
   definition records `result=none`; every supported value result records
   `result=INTEGER`.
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
keeps the complete input at the start of a 40 KiB byte array. The
[emitter](parts/streams.inc) appends assembly there after EOF. Offsets
always refer to the original stream. The last successful byte can occupy
index 40,959. There is no terminator, alignment gap, heap or spill file.
Every previously fitting pair of lengths still fits.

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
reference helper. **NATIVE itself has a 4,032-byte bound** on the deep input
below. Its normal executable reserves and commits 16 KiB.

### Count the frames

[The host check](compiler_stack.py) reads the actual assembly emitted by
Stage 0 CC. It counts eight bytes for each return address, eight for each
saved frame pointer and the fixed allocation in each prologue. The stream
entry saves RBX and allocates 32 bytes. Its stream stubs need only a return
address. Interrupt handlers run on a separate kernel stack.

The 73,216-byte code section starts at 0x40001000. The first instruction
of `expression` is at 0x4000D768. A host regression marks that label global
only in a private assembly copy, reads its native COFF offset relative to
`program_main`, and resolves `program_main` through the linked PE entry CALL
and reviewed 12-byte stub. The marked and unmarked PE images must be identical.
The splice check uses a 32-byte frame and finishes before recursive parsing.
The `fits` leaf charges 48 bytes,
including its return slot and saved RBP. Its calls from `put` and
`compile_stream` leave the deepest path unchanged.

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
| `lookup`, `same`, `span` and a character test | 48 + 64 + 48 + 32 |
| **Total** | **4,032** |

The argument conversion path from `atom` is also bounded by 192 bytes.
`argument`, `convert`, `node` and `fail` cost 48 + 48 + 64 + 32.
List construction starts only after conversion returns.
For a compound literal, `pair_literal` costs 48 bytes. Its tag comparison
costs another 144 through `same`, `span` and a character test. Its token
path also costs 144 through `need`, `next`, `trivia` and `peek`.
The innermost `layout_query` has the same 64-byte frame as `atom`.
Its `find_tag` and `find_field` calls each cost 48 bytes, like `lookup`
and `enumerator`. The address and field parsers each cost 64 bytes and
run separately from `atom`. Looking up an object costs 48 bytes.
These paths reach the same bound. The host accepts this byte budget
and refuses 4,031. A separate synthetic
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
control 392 bytes below the initial stack top. Each nested call arrives
another 144 bytes lower. The 24th reaches the identifier comparison.
One more pair of parentheses produces `byte 68 - nesting limit` and no
usable assembly. Expect 3,984 bytes on that run. It reaches `take`, `next`,
`trivia` and `peek` (144 bytes) before refusing the next expression.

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

Two temporary copies of the same 80,384-byte compiler differ from the
original only in the stack reserve and commit fields. A 4 KiB stack leaves
64 bytes beyond the static bound. This compiler needs 38 frames
including the image, launch record, stack and leaf table. An 8 KiB request
needs 39. The normal 16 KiB request needs 41.

Suspend the smaller compiler, hold the remaining physical frames and abort
it to return exactly 38 frames. The monitor must refuse the 39-frame launch
without changing buffer or frame ownership. The 38-frame launch then uses
the same input and destinations successfully. Release the held frames and
retry both the refused compiler and the original NATIVE. Require identical
assembly and diagnostics, unchanged input and saved output, and a second
successful execution of the earlier external-call program. The monitor's
boot-wide frame peak includes deliberate pressure. Use the per-launch
figures in `compiler_stack.pressure` for compiler costs.

## Implementation gaps

This is the first working path toward [C23](https://github.com/Mega-DOS/Design/blob/main/docs/adr/0002-restricted-c.md).
It handles ASCII input, simple unescaped printable character literals and
zero-terminated string literals with six simple escapes,
decimal and hexadecimal integers with optional unsigned suffix, `true`, `false`,
parentheses, unary minus, logical negation, addition, subtraction, multiplication,
`unsigned int` division (`/`) and remainder (`%`), left shifts
(`<<`), unsigned right shifts (`>>`), bitwise AND (`&`), less-than (`<`) and greater-than (`>`)
comparisons, `<=`, `>=`, `==`, short-circuit `&&` and `||`, conditional expressions
and calls to earlier helpers.
An external prototype accepts `void` or up to five optionally named
parameters. Each can be an integer including a named enum, a complete
named record or a single pointer to plain `char` or such a record.
The `extern` keyword is optional.
Compatible declarations share a
signature. AS receives one `.extern` per referenced helper. A conflicting
declaration points to the later name. A missing or extra argument points
to the closing parenthesis, extra comma or unexpected first argument.
Only prototypes may take records by value. Calls support
[void statements and two-field literals](#call-a-void-function). Void
definitions can end at the closing brace, with `return;`, or with a guarded
`if` that returns no value. A value on any void return is refused.
Definitions require names
for all parameters. Pointer arguments preserve the tag and may add
`const` to the pointee. Literal zero can supply a null pointer.
Pointers can serve as conditions. The first four arguments can be
computed. AS can load R8 only from an immediate. For an int or long
parameter of either signedness or a named enum, CC accepts a fifth argument if parsing
produces a literal node from 0 to 2,147,483,647. This includes record
layout queries folded to a literal. CC refuses other cases before emission.
Each non-void definition has an integer result, a final return and optional guarded returns.
[FILTER](filter.md) adds a limited form of local declaration, fixed byte
arrays, stores and non-nested loops. Character-pointer parameters support
indexed reads with an integer expression, and scalar locals support `+=`.
The entry is
`long program_main(void)`. A helper can be local with `static` or
exported from a separate translation.

Everything outside those forms remains implementation work. In particular,
general address-taking and dereference, pointer arithmetic, more integer ranks,
escaped and wide character literals, signed and 64-bit division and remainder,
signed right shifts, `!=`, and bitwise operations other than `&`,
general statements and declarations, more arguments, general preprocessing,
general aggregate values, floating point and definitions after an emitted import
remain open.
Diagnostics currently identify the first error by zero-based physical byte
offset. Broader diagnostic coverage and the later self-build milestones remain
open. The stack checks cover this Stage 0 build and the named inputs.
Future compiler builds need their own accounting.
