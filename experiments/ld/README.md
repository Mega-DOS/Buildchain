# Link ordinary Stage 0 programs

[LD.EXE](ld.c) reads one stream, writes one PE32+ program and reports the outcome on a separate diagnostic stream. Supply one raw AMD64 COFF object from [AS](../as/README.md) as in [Buildchain #3](https://github.com/Mega-DOS/Buildchain/issues/3), or two to four direct objects. [Buildchain #30](https://github.com/Mega-DOS/Buildchain/issues/30) adds the fourth slot to the [counted experiment](https://github.com/Mega-DOS/Buildchain/issues/24). LD needs no directory lookup or host linker.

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

The monitor passes one input handle. Its [`objects DEST A B [C]` command](https://github.com/Mega-DOS/Core/blob/4feeb1390bf4771c88097ef5aa434cc3a6f0e565/monitor/docs/operator.md#collect-guest-objects-for-ld) collects two or three guest buffers into a private `MDL0` stream. For four inputs the observer frames exported copies. Native four-buffer collection is tracked in [Core #118](https://github.com/Mega-DOS/Core/issues/118). Keep the original AS buffers and the last good program while building a fresh destination.

| Field | Bytes | Rule |
| --- | ---: | --- |
| Magic | 4 | ASCII `MDL0`, hex `4d 44 4c 30` |
| Count | 4 | Little-endian unsigned 2, 3 or 4 |
| Length | 4 per object | Little-endian unsigned size of the following object, greater than zero |
| Object | Length | One complete AS object with its own COFF offsets and symbol indexes |

Repeat **length then object** exactly count times. The entire stream, including the 16, 20 or 24 framing bytes, must fit 128 KiB. There are no names, paths, alignment gaps or trailing bytes. LD checks each length against the remaining input before advancing. Exact magic selects this parser permanently, even on error. All other input goes through the original single-object format, which starts with `64 86`.

The [test fixtures](direct.py) put [`.role program`](../as/README.md#assembling-ordinary-program-objects) first in each source. Assemble the caller and helper separately. For these 380- and 388-byte objects, supply `4d 44 4c 30 02 00 00 00 7c 01 00 00`, the caller bytes, `84 01 00 00` and the helper bytes. `counted(caller, helper)` constructs that 784-byte example. The resulting program returns 42. Adding the 206-byte third object gives 994 bytes of input. Both programs occupy 2,560 bytes.

For four objects, assemble `FOUR` in [direct.py](direct.py) separately. The caller, helper and two library members occupy 380, 197, 255 and 162 bytes respectively. With framing the input is 1,018 bytes. The entry at RVA `0x1000` calls `program_main`, which calls `helper`, then `draw` and finally `glyph`. The return path adds 2 and 3 to 37. The 2,560-byte image also contains pointers to `helper+8` in read-only data, and to `glyph+1` and a private cell in writable data.

LD includes every supplied object. It sorts an index by ascending object length, breaking ties lexicographically by unsigned object bytes. Identical objects are interchangeable. Within each output section it places contributions in that order, with zero padding to four bytes for code and eight for other sections. Permuting the inputs preserves the entire PE. A diagnostic such as `unresolved symbol input 1 OBJECT .text+5 helper` uses the original one-based stream position and the site within that object's section. Competing providers identify both positions.

### Which objects can LD use?

LD targets only an ordinary AMD64 program. Before resolving symbols it checks the COFF header and the one trailing removable `.mdabi` in **every** object, including unused contributions. It checks the section extent and attributes before reading the record. Symbols and relocations cannot belong to that section.

| Input | Accepted declaration |
| --- | --- |
| Raw single object | Legacy 16-byte `MD0-SYSV-LP64-NR` or the exact program record |
| Each member of `MDL0` | Only the [32-byte program record](../as/README.md#assembling-ordinary-program-objects) |

Reassemble legacy members from source. An older LD cannot consume the new objects. The counted framing stays the same. A declaration for a driver, kernel, multiple roles or any mask except `0x01` fails with `program role input N`. A legacy member, a record of the wrong size or a false program claim on an incompatible ABI fails with `program ABI input N`. LD compares the complete schema, length, ABI generation, machine, data model, calling convention, flags and required features with the fixed program target. A valid record hidden in payload bytes has no effect. The PE carries the target record before its PE signature. LD never copies a role from the input to choose the image target.

**Scope.** This private experiment enforces ordinary object compatibility. It cannot distinguish a perfect copy of the expected bytes from AS output or establish who assembled an object. Neither a declaration nor a successful link grants authority. Restricted builds require [separate provenance and proof](https://github.com/Mega-DOS/Design/blob/main/docs/specs/09-native-tools.md#n3--what-must-pass-before-publication). They remain unsupported, along with archive selection and a frozen ABI.

## Input and output

* Require the assembler's AMD64 COFF layout with zero timestamp in every object. Require nonempty .text, optional .rdata, .data and .bss in order, an optional [stack request](../as/README.md#object-and-memory-limits) and the declaration above. Check raw extents, ordered relocation tables, names, symbol rows and string lengths.
* Each object may request a stack with one removable .mdstack containing an eight-byte unsigned little-endian value. All explicit requests must agree. If every object omits the request, use 16 KiB. Accept whole 4 KiB pages from 4 KiB through 256 KiB. Copy the budget to both PE32+ stack fields. Consume both records before layout. Neither accepts symbols or relocations.
* Require one exported `program_main` in code. Reject repeated names within one object and duplicate global definitions across objects, including unused definitions. Local names stay private to their object. Only an exported definition can supply another object’s reference. An unused external declaration creates no demand. Each referenced symbol must have a definition inside a payload section.
* Put the image at 0x40000000. Start code at RVA 0x1000 with a call to `program_main`, preserving the launch pointer and length in RDI and RSI. INT 80h returns the result in RAX to the monitor. UD2 and three padding bytes finish the 12-byte prefix.
* Align sections to 4 KiB in memory and 512 bytes in the file. Text is executable and read-only. Constants are read-only. Data and zero-filled storage are writable. Only .bss has no file payload. The [experimental image profile](https://github.com/Mega-DOS/Core/blob/475798c3f3fd5cd63529a59b091cb9b3d5662b26/monitor/docs/program.md#accepted-image) permits no imports or base relocations.
* For symbol address S, site P and signed in-place addend A, write REL32 as `S + A − (P + 4)` in .text and ADDR64 as `S + A` in .rdata or .data. Require signed 32-bit or unsigned 64-bit results respectively. Validate every site and range before the first output byte. A range error identifies the section, offset, symbol, permitted interval and computed value.

## Limits and checks

One invocation reserves 128 KiB for input and 132 KiB for the staged image. Each combined initialized section, including code before the entry prefix, is limited to 128 KiB. The combined .bss limit is 768 KiB. The limits include alignment between contributions. Across all objects LD accepts 1,024 symbol rows, names up to 127 bytes and 4,096 relocations.

LD checks aggregate sizes, then places contributions and validates every member’s string table, symbol rows, relocation kinds, sites and indices. Only then does it compare definitions across objects and bind imports. A third pass applies fix-ups. All three passes share one section table. The 16 KiB symbol table stores four 32-bit fields per row. Six four-entry arrays use 192 bytes for object positions, lengths, order and section placement. Names and relocation rows remain in the input.

The seed and replacement compilers reported identical sizes. The CC arena holds the source and assembly together. The four-object version uses slots 0 through 3 of the existing index. Symbol providers and diagnostics retain the original one-based positions.

| Replacement build | Counted at `e0eeae1` | Program checks | Four objects | Capacity (bytes) |
| --- | ---: | ---: | ---: | ---: |
| C source | 20,846 | 21,495 | 21,759 | Shared CC arena |
| CC assembly | 116,982 | 119,337 | 119,333 | 131,072 |
| CC arena used | 137,828 | 140,832 | 141,092 | 507,904 |
| AS object | 27,264 | 27,835 | 27,702 | 32,768 |
| Rebuilt LD | 24,576 | 24,576 | 24,576 | 32,768 |
| Rebuilt LD .bss | 282,972 | 282,972 | 282,972 | 786,432 |

On arm64 macOS, Apple Clang 21.0.0 and Zig 0.14.1's LLD 19.1.7 produced an 11,264-byte cross-built LD. Clang's static frame reports and emitted direct calls bound its stack at 408 bytes of 256 KiB. The rebuilt LD's emitted fixed frames and call graph bound its stack at 512 bytes of 16 KiB, up from 496 bytes. Both counts include saved registers and eight bytes per call including entry. These bounds apply to these LD builds. The author of each linked program remains responsible for its own stack budget.

Adding 130,054 zero bytes to the caller’s initialized data fills the four-object input to exactly 131,072 bytes. Its image takes 132,608 bytes. One extra input byte fails before output. A destination one byte short retains only an incomplete prefix. Drop the failed destination and retry with the original input.

### Earlier two- and three-object guest checks

The private Q35 trial used [Core `4b40364`](https://github.com/Mega-DOS/Core/tree/4b403648fdd866018734abacb164a3eb20f85426) on QEMU 10.0.12 and 11.2.0. On each engine the [reviewed seeds](https://github.com/Mega-DOS/Buildchain/tree/9ab82c03c4db6270562156b416c1a30329f31939) built AS and LD from their complete replacement sources. Their assembly, objects and executables matched the host references. We ran the following checks with both the cross-built pair and the guest-built pair.

1. Assemble the [sources](direct.py) separately in the guest. Keep each object. Inspect exported copies, add only the framing and upload the stream. Link into a fresh buffer. Run the image and keep it for the refusal tests.
2. Compare both orders of two objects and all six orders of three with the independent image bytes. Run every result. Check a raw legacy object and a raw program object separately.
3. Try the [invalid members](direct.py), including a kernel role, a widened mask and an unsupported feature at each input position. At each position also try a legacy object and a legacy marker extended with the program record’s last 16 bytes. Check the reported input, the rejected destination and the original bytes. Try a one-byte-short image buffer separately.
4. Run the earlier image after each refusal. Retry with the original inputs and compare the whole image. Replace only the helper, then run the new and old images.

Each pair on each engine ran 13 assemblies and 38 links, including six AS refusals and 25 LD refusals. The original program kept returning 42. Retry reproduced its bytes and the changed program returned 43. Cross-built AS and LD reserved up to 248 and 140 frames respectively. Rebuilt AS and LD reserved up to 204 and 84. Buffer use peaked at 752 KiB including rebuilds. Every run returned all frames and buffers.

### Four-object guest check

Use the [reviewed seeds](https://github.com/Mega-DOS/Buildchain/tree/9ab82c03c4db6270562156b416c1a30329f31939) and a [Core monitor](https://github.com/Mega-DOS/Core/tree/4feeb1390bf4771c88097ef5aa434cc3a6f0e565) prepared for the [three-boot control](https://github.com/Mega-DOS/Core/blob/main/docs/test/toolchain.md). From this Buildchain checkout, run the following commands. For QEMU 11, repeat the last command with the same `--engine-profile qemu11`, `--qemu` and `--resources` arguments as the control.

```sh
export MD_CORE=../Core-cc65
make assembler linker
PYTHONPATH=../Core python3 -Bu experiments/ld/q35_four.py --buildchain ../Buildchain-reviewed
```

[The observer](q35_four.py) runs the cross-built AS and LD, drops them and rebuilds AS and LD in the guest. It checks each rebuild stage against host results from the reviewed tools and removes the seeds before running the replacements. It frames copies of guest AS output for LD. [Core #118](https://github.com/Mega-DOS/Core/issues/118) covers native collection separately. These direct inputs exercise neither archive selection nor a complete CHARMAP build.

On QEMU 10.0.12 and 11.2.0 each pair ran ten assemblies and 38 links. All 11 successful links returned programs that exited with 42, including raw legacy and program objects, both orders of two, three and four objects, exact fit and two retries. After each of 27 refusals the observer checked the rejected output, diagnostic and retained input, then compared and ran the original executable. It also read back the separate objects before retrying. Both orders and both builds produced the same image on both engines. The host tests cover all 24 permutations.

Ten refusals pair a malformed caller with competing providers or an unresolved import, in both orders. For example, a truncated string table takes precedence over duplicate definitions. A bad relocation kind takes precedence over an unresolved reference to `glyph`. Both errors identify the caller at its original input position, 1 or 4.

LD peaked at 140 reserved frames for the cross-build and 84 for the replacement. AS peaked at 248 and 204 frames respectively. The four-object programs needed 10 frames normally and 41 at the input limit. Named buffers peaked at 752 KiB including rebuilds. Each run returned its frames and both pairs left the buffer pool empty.

[Host tests](test_ld.py) compare complete images with Core's writer using independently packed objects, precomputed patches and real AS output. The [stream harness](../as/host_streams.c) splits reads and limits each output independently. The low fixed image base makes the ADDR64 upper endpoint unreachable in an ordinary link. A [direct test](test_limits.c) exercises that endpoint and one beyond it.

*Co-authored by Mega-DOS contributors and OpenAI Codex.*
