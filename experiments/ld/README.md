# Link one object on Stage 0

[LD.EXE](ld.c) is an ordinary x86-64 program for [Buildchain #3](https://github.com/Mega-DOS/Buildchain/issues/3). It reads one complete object from [AS](../as/README.md), writes one PE32+ program and reports the outcome on a separate diagnostic stream. The monitor passes no arguments. This gives each tool a single input without introducing files or a container for objects.

## Rebuild LD

[`bootstrap.c`](bootstrap.c) is the complete replacement-LD translation unit.
It contains no include directive and needs no guest preprocessing or host-side
source splice. Its pure linker core, from `align` through `link_object`, is
byte-for-byte identical to [`ld.c`](ld.c). Only the launch shell changes: it
uses CC's single-byte input, output and log calls, including dynamic linker
diagnostics.

Run the native reference and the seed CC → AS → LD chain with the pinned Core
writer:

```sh
make test-bootstrap-linker MD_CORE=../Core-cc65
```

The regression preserves the ordinary source's first unsupported diagnostic,
compiles the complete replacement, assembles and links it, and compares a
native-Clang reference with ordinary LD. Both link the replacement object, an
independently packed relocation object and a separately assembled program
that returns 29. The reference build also checks short output, short log, read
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

## Input and output

* Accept the assembler's AMD64 COFF layout with zero timestamp. Require nonempty .text, optional .rdata, .data and .bss in order, an optional [stack request](../as/README.md#object-and-memory-limits) and exactly one trailing removable .mdabi containing the 16 bytes `MD0-SYSV-LP64-NR`. Check raw extents, ordered relocation tables, names, symbol rows and string lengths.
* Without a request, use a 16 KiB stack. Otherwise require one removable .mdstack with an eight-byte unsigned little-endian value. Accept whole 4 KiB pages from 4 KiB through 256 KiB. Copy the budget to both PE32+ stack fields. Consume both records before layout. Neither accepts symbols or relocations.
* Require one exported `program_main` in code. Reject duplicate names. An unused external declaration creates no demand. Each referenced symbol must have a definition inside a payload section.
* Put the image at 0x40000000. Start code at RVA 0x1000 with a call to `program_main`, preserving the launch pointer and length in RDI and RSI. INT 80h returns the result in RAX to the monitor. UD2 and three padding bytes finish the 12-byte prefix.
* Align sections to 4 KiB in memory and 512 bytes in the file. Text is executable and read-only. Constants are read-only. Data and zero-filled storage are writable. Only .bss has no file payload. The [experimental image profile](https://github.com/Mega-DOS/Core/blob/475798c3f3fd5cd63529a59b091cb9b3d5662b26/monitor/docs/program.md#accepted-image) permits no imports or base relocations.
* For symbol address S, site P and signed in-place addend A, write REL32 as `S + A − (P + 4)` in .text and ADDR64 as `S + A` in .rdata or .data. Require signed 32-bit or unsigned 64-bit results respectively. Validate every site and range before the first output byte. A range error identifies the section, offset, symbol, permitted interval and computed value.

## Limits and checks

One invocation has a 128 KiB object buffer, a 132 KiB image buffer and a 256 KiB stack. Code and initialized sections each have a 128 KiB limit. The independent 768 KiB limit on .bss bounds the virtual extent before page rounding. The object can have at most 1,024 symbols, 127 bytes per name and 4,096 relocations in all. LD validates the stack reservation. Measuring actual usage and choosing a sufficient budget remain the author’s responsibility. Multiple objects, libraries, restricted builds and a [permanent ABI](https://github.com/Mega-DOS/Design/issues/23) remain future work.

[Host tests](test_ld.py) compare complete images with Core's writer using independently packed objects, precomputed patches and real AS output. The [stream harness](../as/host_streams.c) splits reads and limits each output independently. The low fixed image base makes the ADDR64 upper endpoint unreachable in an ordinary link. A [direct test](test_limits.c) exercises that endpoint and one beyond it.

*Co-authored by Mega-DOS contributors and OpenAI Codex.*
