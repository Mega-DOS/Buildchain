# Buildchain

Buildchain is the home of the native C compiler, assembler and linker for [Mega-DOS](https://mega-dos.dev/). The first experiment cross-builds an ordinary x86-64 program that reads C and emits assembly through the Stage 0 monitor. A [second experiment](experiments/as/README.md) assembles that text into AMD64 COFF on the guest. The [linker](experiments/ld/README.md) turns one such object into an ordinary program in the same boot.

## Build the first experiment

Use Git, Make, Python 3.9 or newer, Clang with C23 and x86-64 support, and LLD. The experiment uses the provisional program image writer, ABI checks, entry stub and stream header from [Core at ac82d54](https://github.com/Mega-DOS/Core/tree/ac82d547e7a8ab3bd1ab0c38ef29e6761cb0c3ab). It reads an existing checkout at `../Core`. For a separate pinned checkout, run these commands from Buildchain.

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

## Build the assembler

Use the same pinned Core checkout. These targets leave the compiler sources and its `.build/cc65` directory untouched.

```sh
make assembler MD_CORE=../Core-cc65
make test-assembler MD_CORE=../Core-cc65
```

The archived [assembler guide](experiments/as/README.md) gives the syntax, limits, object format, verification steps and the separate compiler revision for [Core #72](https://github.com/Mega-DOS/Core/issues/72). That revision predates the [native linker](#build-the-linker). The two targets write the assembler and manifest to `.build/as` and run host checks respectively.

## Build the linker

Use the same pinned Core checkout. Build LD.EXE and its manifest under `.build/ld` and run the host checks.

```sh
make linker test-linker MD_CORE=../Core-cc65
```

The [linker guide](experiments/ld/README.md) describes the accepted objects, limits, entry sequence and how to run the result in [Core #73](https://github.com/Mega-DOS/Core/issues/73).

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

Track work in [GitHub Issues](https://github.com/Mega-DOS/Buildchain/issues). See the [contribution guide](https://github.com/Mega-DOS/.github/blob/main/CONTRIBUTING.md). Original project material and all three experiments use the [MIT license](LICENSE).

*Co-authored by Mega-DOS contributors and OpenAI Codex.*
