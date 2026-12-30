# Link ordinary Stage 0 programs

[LD.EXE](ld.c) reads one stream, writes one PE32+ program and reports the outcome on a separate diagnostic stream. Supply one raw AMD64 COFF object from [AS](../as/README.md) as in [Buildchain #3](https://github.com/Mega-DOS/Buildchain/issues/3), or try two or three direct objects in the bounded [Buildchain #24](https://github.com/Mega-DOS/Buildchain/issues/24) experiment. LD needs no directory lookup or host linker.

## Rebuild LD

[`bootstrap.c`](bootstrap.c) is the complete replacement-LD translation unit.
It contains no include directive and needs no guest preprocessing or host-side
source splice. Its pure linker core, from `enum kind` through `link_object`, is
byte-for-byte identical to [`ld.c`](ld.c). The replacement launch shell
uses CC's single-byte input, output and log calls, including dynamic linker
diagnostics.

Run the native reference and the seed CC → AS → LD chain with the pinned Core
writer.

```sh
make test-bootstrap-linker MD_CORE=../Core-cc65
```

The regression preserves the ordinary source's first unsupported diagnostic,
compiles the complete replacement, assembles and links it, and compares a
native-Clang reference with ordinary LD. Both link the replacement object, an
independently packed relocation object and a separately assembled program
that returns 29. The tests compare the two shells on counted input and refusal diagnostics. The reference build also checks short output, short log, read
failure, the 128 KiB input limit and a clean retry.

The [LD-only trial](https://github.com/Mega-DOS/Core/blob/main/docs/test/self-host-ld.md)
recorded the following sizes at [Buildchain `2ca943d`](https://github.com/Mega-DOS/Buildchain/tree/2ca943dfaa8cac21e0f83c3fe814b934739af28c).
The [later replacement source](https://github.com/Mega-DOS/Buildchain/blob/3c238e348bfd9e9027391e9fc46f0d7d08839b63/experiments/ld/bootstrap.c)
is 15,674 bytes. Use each trial’s pinned source and seeds to reproduce its
measurements. The 16 KiB source reservation belongs to that first trial.
The [current checks](../ccstream/README.md#capacity-checks) measure the
combined cost of the C source and its assembly.

| Artifact | Bytes | Guest reservation |
| --- | ---: | ---: |
| `bootstrap.c` | 15,673 | 16 KiB source |
| CC assembly | 90,089 | 128 KiB |
| AS object | 20,319 | 32 KiB |
| rebuilt LD | 19,456 | 32 KiB |
| second object / program | 159 / 1,024 | 16 KiB / 16 KiB |

The native harness in [`bootstrap_host.c`](bootstrap_host.c) exists only for
the host oracle. Core drops the seed linker and uses the rebuilt LD in the
guest to link the second program before running it. The observer exports
copies of assembly and objects for inspection. AS and LD read the original
guest buffers directly.

## Try it

Use the [pinned Core writer and prerequisites](../../README.md#build-the-first-experiment). From a clean Buildchain checkout, run

```sh
make linker test-linker MD_CORE=../Core-cc65
```

[The builder](build_ld.py) writes `.build/ld/LD.EXE` and `.build/ld/manifest.json`. Verify the byte count and SHA-256 against the manifest before upload. It records both revisions, build tree state, source digest and tool versions. A failed build leaves the prior pair intact. Publication replaces the manifest last and restores the old executable if that replacement fails. The renames are separate, so verify the pair again after interruption.

For the [Buildchain `0e117ef` reference build](https://github.com/Mega-DOS/Buildchain/tree/0e117ef5da4486f08b205a871906658f6d2e53fb) on arm64 macOS, Apple Clang 21.0.0 and LLD 19.1.7 from Zig 0.14.1 produced 8,704 bytes with SHA-256 `62939cb7039081f213eff901d4b29072dc72766c1b90e16790181ac274e93f13`.

Upload LD as `LD`. Leave the completed `OBJECT` from AS in place. For the [small C example](../cc65/linear.c), reserve two empty buffers and enter

```text
create PROGRAM 32K
create LDLOG 512
run LD OBJECT PROGRAM LDLOG
```

On success LD exits 0 and writes `linked` followed by CRLF. Then `run PROGRAM` should return 29. A rejected input or short destination gives status 1. Missing streams, an invalid launch or a failed diagnostic write gives status 2. The monitor keeps failed output incomplete. Inspect any prefix with `dump`. Drop PROGRAM and LDLOG, create fresh destinations and reuse OBJECT for a retry.

[Core #73](https://github.com/Mega-DOS/Core/issues/73) exercises this handoff with the original tools before retrieving the text, object or executable. For the larger programs in [Buildchain #4](https://github.com/Mega-DOS/Buildchain/issues/4), use the [matching tools and Core #74 check](../../README.md#check-the-combination-on-q35).

## Counted input for the Core experiment

The monitor still passes one input handle. The private `MDL0` experiment describes the exact bytes that a test driver can supply to that handle. The existing monitor does not collect objects or create this stream. Keep the original AS buffers and the last good program while building a fresh destination.

| Field | Bytes | Rule |
| --- | ---: | --- |
| Magic | 4 | ASCII `MDL0`, hex `4d 44 4c 30` |
| Count | 4 | Little-endian unsigned 2 or 3 |
| Length | 4 per object | Little-endian unsigned size of the following object, greater than zero |
| Object | Length | One complete AS object with its own COFF offsets and symbol indexes |

Repeat **length then object** exactly count times. The entire stream, including the 16 or 20 framing bytes, must fit 128 KiB. There are no names, paths, alignment gaps or trailing bytes. LD checks each length against the remaining input before advancing. Exact magic selects this parser permanently, even on error. All other input goes through the original single-object format, which starts with `64 86`.

The [test fixtures](direct.py) assemble a caller and helper separately. For these 364- and 372-byte objects, supply `4d 44 4c 30 02 00 00 00 6c 01 00 00`, the caller bytes, `74 01 00 00` and the helper bytes. `counted(caller, helper)` constructs that 752-byte example. The resulting program returns 42. Adding the 190-byte third object gives 946 bytes of input. Both programs occupy 2,560 bytes.

LD includes every supplied object. It sorts an index by ascending object length, breaking ties lexicographically by unsigned object bytes. Identical objects are interchangeable. Within each output section it places contributions in that order, with zero padding to four bytes for code and eight for other sections. Permuting the inputs preserves the entire PE. A diagnostic such as `unresolved symbol input 1 OBJECT .text+5 helper` uses the original one-based stream position and the site within that object's section. Competing providers identify both positions.

**Scope.** Use only ordinary program fixtures. Every object must carry the existing experimental ABI marker. Neither that marker nor the framing attests to a producer-checked role. Full role validation still needs producer coordination. Restricted, kernel and privileged builds, libraries and a permanent [ABI and layout convention](https://github.com/Mega-DOS/Design/issues/23) remain outside this experiment.

## Input and output

* Require the assembler's AMD64 COFF layout with zero timestamp in every object. Require nonempty .text, optional .rdata, .data and .bss in order, an optional [stack request](../as/README.md#object-and-memory-limits) and exactly one trailing removable .mdabi containing the 16 bytes `MD0-SYSV-LP64-NR`. Check raw extents, ordered relocation tables, names, symbol rows and string lengths.
* Each object may request a stack with one removable .mdstack containing an eight-byte unsigned little-endian value. All explicit requests must agree. If every object omits the request, use 16 KiB. Accept whole 4 KiB pages from 4 KiB through 256 KiB. Copy the budget to both PE32+ stack fields. Consume both records before layout. Neither accepts symbols or relocations.
* Require one exported `program_main` in code. Reject repeated names within one object and duplicate global definitions across objects, including unused definitions. Local names stay private to their object. Only an exported definition can supply another object’s reference. An unused external declaration creates no demand. Each referenced symbol must have a definition inside a payload section.
* Put the image at 0x40000000. Start code at RVA 0x1000 with a call to `program_main`, preserving the launch pointer and length in RDI and RSI. INT 80h returns the result in RAX to the monitor. UD2 and three padding bytes finish the 12-byte prefix.
* Align sections to 4 KiB in memory and 512 bytes in the file. Text is executable and read-only. Constants are read-only. Data and zero-filled storage are writable. Only .bss has no file payload. The [experimental image profile](https://github.com/Mega-DOS/Core/blob/475798c3f3fd5cd63529a59b091cb9b3d5662b26/monitor/docs/program.md#accepted-image) permits no imports or base relocations.
* For symbol address S, site P and signed in-place addend A, write REL32 as `S + A − (P + 4)` in .text and ADDR64 as `S + A` in .rdata or .data. Require signed 32-bit or unsigned 64-bit results respectively. Validate every site and range before the first output byte. A range error identifies the section, offset, symbol, permitted interval and computed value.

## Limits and checks

One invocation reserves 128 KiB for input and 132 KiB for the staged image. Each combined initialized section, including code before the entry prefix, is limited to 128 KiB. The combined .bss limit is 768 KiB. The limits include alignment between contributions. Across all objects LD accepts 1,024 symbol rows, names up to 127 bytes and 4,096 relocations. It checks aggregate sizes, places contributions and records symbols, then revisits the input to apply fix-ups. The three passes share one section table. The 16 KiB symbol table stores four 32-bit fields per row. Six four-entry arrays use 192 bytes for object positions, lengths, order and section placement. Names and relocation rows remain in the input.

The following measurements compare the single-object source at `3c634da` with the counted-input experiment. The seed and replacement compilers reported identical sizes. The CC arena holds the source and assembly together.

| Replacement build | Before (bytes) | Counted input (bytes) | Capacity (bytes) |
| --- | ---: | ---: | ---: |
| C source | 15,674 | 20,846 | Shared CC arena |
| CC assembly | 85,609 | 116,982 | 131,072 |
| CC arena used | 101,283 | 137,828 | 507,904 |
| AS object | 19,515 | 27,264 | 32,768 |
| Rebuilt LD | 18,432 | 24,576 | 32,768 |
| Rebuilt LD .bss | 278,648 | 282,972 | 786,432 |

On arm64 macOS, Apple Clang 21.0.0 and Zig 0.14.1's LLD 19.1.7 produced an 11,264-byte cross-built LD. Clang's static frame reports and emitted direct calls bound its stack at 408 bytes of 256 KiB. The rebuilt LD's emitted fixed frames and call graph bound its stack at 496 bytes of 16 KiB. Both counts include saved registers and eight bytes per call including entry. These bounds apply to these LD builds. The author of each linked program remains responsible for its own stack budget.

An exact 128 KiB test stream produces a 131,584-byte image. One extra input byte fails before output. A destination one byte short retains only an incomplete prefix. Drop the failed destination and retry with the original input.

The private Q35 trial used the [reviewed seeds](https://github.com/Mega-DOS/Buildchain/tree/9ab82c03c4db6270562156b416c1a30329f31939) with [Core `542a3c1`](https://github.com/Mega-DOS/Core/tree/542a3c1dd741ebc2d05e34d4844b1a269c149271) on QEMU 10.0.12 and 11.2.0. Guest AS assembled each input separately. The observer exported copies, added framing and uploaded one stream. The cross-built LD reserved up to 140 frames and the LD rebuilt on Q35 reserved up to 84. Both linked the fixtures in the guest, where the monitor ran each successful output. All eight input orders matched the expected images. After nine invalid inputs and a short output, the original objects were intact and the retained image still returned 42. Changing only the helper produced 43. The Core-side collection of inputs remains open.

[Host tests](test_ld.py) compare complete images with Core's writer using independently packed objects, precomputed patches and real AS output. The [stream harness](../as/host_streams.c) splits reads and limits each output independently. The low fixed image base makes the ADDR64 upper endpoint unreachable in an ordinary link. A [direct test](test_limits.c) exercises that endpoint and one beyond it.

*Co-authored by Mega-DOS contributors and OpenAI Codex.*
