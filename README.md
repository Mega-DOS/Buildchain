# Buildchain

[Mega-DOS](https://mega-dos.dev/) has two C compilers. The Stage 0
compiler (CC), assembler (AS) and linker (LD) can build [COPY](#build-copy-from-c)
and replacements for all three tools from self-contained C sources.

Stage 0 also builds the [new compiler](compiler/README.md) on Q35. Routine
host inspection compiles its ordinary `compiler/cc.c` entry, which includes
the parts directly. `make compiler-source` checks and joins the
[ordered parts](compiler/README.md#assemble-the-compiler-source) for the
pinned Stage 0 and Q35 compatibility path.
Once we remove CC, the new compiler works with the same AS and LD.
It handles a small part of C23. On AMD64 Linux, the full compiler can
[compile its own hosted source](compiler/README.md#build-the-compiler-on-amd64-linux).
The resulting CC can [rebuild itself twice](compiler/README.md#rebuild-cc-after-removing-the-seed)
from the original sources and run independently checked programs.

| Start here | What you can check |
| --- | --- |
| [Inspect the new C23 compiler and build it on Q35](compiler/README.md) | Compile its ordinary host entry, then remove Stage 0 CC and run 83 programs with the new compiler, AS and LD. |
| [Cross-build the full compiler for Mega-DOS](compiler/README.md#cross-build-the-full-compiler-for-mega-dos) | Bind a clean Linux fixed point to a separate PE seed, then use it with pinned guest AS/LD on QEMU 10 and 11. |
| [Rebuild the Stage 0 tools on three fresh boots](https://github.com/Mega-DOS/Core/blob/eb324e30039bfddfb7d7194b389435084feb5703/docs/test/toolchain.md) | Compare two generations of replacements and check their answers independently. |
| [Print TinyCC assembly on the host](experiments/ld-trial/README.md#reproduce-on-arm64-macos) | Inspect the call to a function from LD without booting a guest. |
| [Compare both compilers on Q35](https://github.com/Mega-DOS/Core/blob/main/docs/test/ld-trial.md#run-the-trial) | Run both programs and compare their 64-bit results with Clang. |
| [Rebuild LD from source](experiments/ld/README.md#rebuild-ld) | Drive the complete replacement source through seed CC, AS and LD. |
| [Build the first compiler](#build-the-first-experiment) | Cross-build the original arithmetic experiment and run its host tests. |

From Buildchain, `make compiler-host` builds the ordinary host compiler
directly from `compiler/cc.c` and `experiments/ld/bootstrap_host.c`.
`make test-compiler-entry` checks that the public host stream observes an
edit to an included part. These commands do not join the parts or consult
the Stage 0 digest. Use `make test-compiler MD_CORE=../Core-cc65` for the
full bridge and migration qualification, including the pinned Stage 0 build.

```sh
make compiler-host test-compiler-entry
CLANG=/path/to/clang make compiler-host test-compiler-entry
make test-compiler MD_CORE=../Core-cc65
```

## How a guest build works

The host builds three ordinary programs called **seeds**. Upload them to
the monitor. CC translates C into assembly text. [AS](experiments/as/README.md)
encodes that text as one AMD64 COFF object. [LD](experiments/ld/README.md)
turns the object into a program the monitor can run immediately.
The assembly and object stay in guest memory between commands. Core exports
copies for inspection. The next tool reads the original guest buffer.

Core checks the exact revision and bytes of each seed. Start with the
guide for your test. The [new compiler](compiler/README.md#reproduce-the-checks)
and the [LD comparison](#compare-the-compilers-on-ld) use different revisions.

## Build the first experiment

Use Git, Make, Python 3.9 or newer, Clang with C23 and x86-64 support,
and LLD. From Buildchain, prepare a sibling checkout for the [Core image
writer](https://github.com/Mega-DOS/Core/tree/ac82d547e7a8ab3bd1ab0c38ef29e6761cb0c3ab).
If you already have that revision in `../Core-cc65`, skip the two Git commands.
The [`MD_CORE`](#md_core) setting selects it for each build.

```sh
git clone https://github.com/Mega-DOS/Core.git ../Core-cc65
git -C ../Core-cc65 switch --detach ac82d547e7a8ab3bd1ab0c38ef29e6761cb0c3ab
make build MD_CORE=../Core-cc65
make test MD_CORE=../Core-cc65
```

The build uses `clang` and `lld-link` on your path. Set `CLANG` and `LLD_LINK` to override them. In the absence of `lld-link`, Core can use `zig lld-link` from its tool cache or your path. The reference build used Apple Clang 21.0.0 and Zig 0.14.1 with LLD 19.1.7 on arm64 macOS.

- [Build script](experiments/cc65/build.py) writes `.build/cc65/CC.EXE` and `.build/cc65/manifest.json`. The manifest records both revisions, the Buildchain working tree state, tool versions, size and SHA-256 identities. Compare the executable with the manifest before uploading it. Use a clean build for integration evidence.
- [Host checks](experiments/cc65/test_build.py) build twice, check the ordinary program header, reject incompatible link layouts and verify that a failed link preserves both existing files.
- The reference compiler is 9,216 bytes. Its SHA-256 is `7aead0722db02570e227bb5e2512e013b69e21b3864ecf0f70beeb61eeb871f5`. Other host tool versions may produce different bytes.

### Check the host tools

With the same writer checkout, run the full host suite with one command.

```sh
make test-host MD_CORE=../Core-cc65
```

This builds and tests the original compiler, stream tools, all three
bootstrap tools and the [new compiler](compiler/README.md). Make shares
the [capacity checks](experiments/ccstream/README.md#capacity-checks)
across the bootstrap targets. The [Host tools workflow](.github/workflows/host-tools.yml)
runs this command on Linux. Common checks cover repository hygiene separately.
Neither workflow boots Q35. Run the [three-boot test](experiments/ccstream/README.md)
and [compiler qualification](compiler/README.md#reproduce-the-checks) separately.

### MD_CORE

Set `MD_CORE` to the [writer checkout](#build-the-first-experiment) when
building [guest seeds](#how-a-guest-build-works). The default is `../Core`.
The [builder](experiments/cc65/build.py) stops if the revision differs or
the checked build inputs have local edits.

For `make compiler-q35`, `CORE` selects the newer checkout that runs the
monitor. `STAGE0` selects a separate Buildchain checkout containing the
reviewed seeds. Run the target from the checkout containing the new compiler.
The [setup commands](compiler/README.md#reproduce-the-checks) pin all four.

## Build the assembler

Use the same pinned Core checkout. These targets leave the compiler sources and its `.build/cc65` directory untouched.

```sh
make assembler MD_CORE=../Core-cc65
make test-assembler MD_CORE=../Core-cc65
```

The [assembler guide](experiments/as/README.md) gives the syntax, limits, object format and verification steps. The two targets write the assembler and manifest to `.build/as` and run host checks respectively.

## Build the linker

Use the same pinned Core checkout. Build LD.EXE and its manifest under `.build/ld` and run the host checks.

```sh
make linker test-linker MD_CORE=../Core-cc65
```

The [linker guide](experiments/ld/README.md) describes the accepted objects, limits, entry sequence and stack budget.

Check the self-contained replacements with the same writer before the
[guest rebuild](https://github.com/Mega-DOS/Core/blob/main/docs/test/self-host-cc.md).

```sh
make test-bootstrap-compiler test-bootstrap-assembler test-bootstrap-linker MD_CORE=../Core-cc65
```

These targets include the [capacity checks](experiments/ccstream/README.md#capacity-checks).
Run `make test-bootstrap-capacity MD_CORE=../Core-cc65` on its own to see
how much space remains when each chain rebuilds CC, AS and LD.

## Build COPY from C

[Buildchain #5](https://github.com/Mega-DOS/Buildchain/issues/5) uses a [separate stream compiler](experiments/ccstream/README.md), the extended assembler and the ordinary linker. [COPY](experiments/ccstream/copy.c) runs its loop and handles errors in C. The compiler emits the launch and stream routines in the same assembly unit. Follow the [guest walkthrough](experiments/ccstream/README.md#try-the-guest-build) to test a short write and change every output byte with one source edit.

## Compare the compilers on LD

The [linker tests](experiments/ld-trial/README.md) start with alignment
and continue through COFF field reads, parsing, layout and LD's pure
`link_object` core. [Follow the two paths](experiments/ld-trial/README.md#what-each-path-does)
to see which steps run in Mega-DOS.

Keep separate Buildchain directories for these Core tests. Even a documentation
commit changes the revision recorded in the manifest.

| Test in Core | Guide with the required revisions |
| --- | --- |
| Reserve a large stack and zero-filled storage | [Tool-sized programs](https://github.com/Mega-DOS/Core/blob/main/docs/test/tool-images.md) |
| Build a binary copy command | [COPY](https://github.com/Mega-DOS/Core/blob/main/docs/test/native-copy.md#repeat-the-four-boots) |
| Compare CC and TinyCC on LD’s alignment function | [LD trial](https://github.com/Mega-DOS/Core/blob/main/docs/test/ld-trial.md#run-the-trial) |
| Read COFF fields with both compilers | [COFF reader](https://github.com/Mega-DOS/Core/blob/main/docs/test/coff-reader.md) |
| Compare section names and measure reader stacks | [Section declarations](https://github.com/Mega-DOS/Core/blob/main/docs/test/sections.md) |
| Parse the section table and compare diagnostics | [Section parser](https://github.com/Mega-DOS/Core/blob/main/docs/test/read-sections.md) |
| Lay out a staged PE image | [Image layout](https://github.com/Mega-DOS/Core/blob/main/docs/test/layout.md) |
| Resolve and relocate one staged object | [Link object](https://github.com/Mega-DOS/Core/blob/main/docs/test/link-object.md) |

## Build a tool-sized program

[Buildchain #4](https://github.com/Mega-DOS/Buildchain/issues/4) separates the amount of zero-filled storage a program requests from the space its files occupy. Save this assembly as `ASSEMBLY`. It requests 512 KiB of zero-filled storage and a 256 KiB stack.

```asm
.stack 262144
.text
.globl program_main
program_main:
    movq $42, %rax
    retq
.bss
    .zero 524288
```

[Upload](https://github.com/Mega-DOS/Core/blob/main/docs/test/native-copy.md#try-four-bytes-at-the-prompt)
the assembler and linker from the same clean build as AS and LD.
Upload the file you saved as ASSEMBLY. Run these commands at the monitor.

```text
create OBJECT 16K
create ASLOG 512
run AS ASSEMBLY OBJECT ASLOG
create PROGRAM 32K
create LDLOG 512
run LD OBJECT PROGRAM LDLOG
run PROGRAM
```

Expect a 247-byte object, a 1,536-byte executable and exit 42. The loader supplies the zero-filled pages. This example checks image capacity. The original arithmetic compiler used here accepts a much smaller language than the [Stage 0 compiler that rebuilds the tools](experiments/ccstream/README.md).

### Check the combination on Q35

[Core #74](https://github.com/Mega-DOS/Core/issues/74) pairs the original
compiler with the first AS and LD that support tool-sized programs.
[Run the four boots in Core](https://github.com/Mega-DOS/Core/blob/main/docs/test/tool-images.md)
to check the image layout, memory pressure and retry.

For [Core #72](https://github.com/Mega-DOS/Core/issues/72) and [Core #73](https://github.com/Mega-DOS/Core/issues/73), keep using the [original AS](https://github.com/Mega-DOS/Buildchain/tree/10d9426680ef92a399cf477eb96cb45e294a63fa) and [original LD](https://github.com/Mega-DOS/Buildchain/tree/9be8ab0128ef23b081ff3a18d286f55c770f99c4) where required. Core checks the identity of each tool. LD from #4 accepts earlier AS output with the default stack. The original LD rejects the new stack record and zero storage beyond 128 KiB.

## Run on Stage 0

[Core #65](https://github.com/Mega-DOS/Core/issues/65) defines the first translation. Upload the compiler as `CC` and one self-contained translation unit as `SOURCE` using the [monitor file protocol](https://github.com/Mega-DOS/Core/blob/ac82d547e7a8ab3bd1ab0c38ef29e6761cb0c3ab/monitor/docs/program.md). With those buffers complete and the two destination names available, enter the following commands.

```text
create ASSEMBLY 16K
create DIAGNOSTICS 512
run CC SOURCE ASSEMBLY DIAGNOSTICS
```

Use [the sample](experiments/cc65/linear.c) for a first run. It should produce assembly for a loop calling `scale` three times and return 29 when assembled, linked with the entry stub and run. Inspect the assembly and the log separately. Discard incomplete assembly. [Core #71](https://github.com/Mega-DOS/Core/issues/71) owns the independent guest integration and failure matrix.

## Scope

The archived [cc65 compiler](experiments/cc65/cc.c) is a feasibility experiment. It uses a 128 KiB arena, a 256 KiB stack and three counted streams with no arguments. It handles functions returning `long`, zero or one `long` parameter, initialized locals, assignments, braced `while` loops, calls, parentheses, decimal constants, addition, subtraction, multiplication, signed less-than and one final return per function.

Keep inputs small, with definitions before use and no arithmetic overflow. Preprocessing, comments, general C types and complete diagnostics are absent. Other inputs can be misinterpreted. The experiment cannot compile itself. The [bootstrap comparison](https://github.com/Mega-DOS/Design/issues/25) and [native tools specification](https://github.com/Mega-DOS/Design/blob/main/docs/specs/09-native-tools.md) guide compiler selection and the eventual replacement of all three tools.

## License and credits

Track work in [GitHub Issues](https://github.com/Mega-DOS/Buildchain/issues). See the [contribution guide](https://github.com/Mega-DOS/.github/blob/main/CONTRIBUTING.md). Original Mega-DOS material uses the [MIT license](LICENSE).
See the [TinyCC source and credits](experiments/ld-trial/README.md#source-and-credits)
for the external compiler and combined build.

*Co-authored by Mega-DOS contributors and OpenAI Codex.*
