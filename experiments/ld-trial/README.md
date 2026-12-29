# The first linker test

[Our CC](https://github.com/Mega-DOS/Buildchain/issues/6) and [the TinyCC adaptation](https://github.com/Mega-DOS/Buildchain/issues/7) both start with [LD](../ld/ld.c). The first complete function we can pass through the same assembler is `align`. It rounds a file offset up to a power-of-two boundary. For example, `align(513, 512)` returns 1024. Converting −1 to unsigned and aligning up to 512 must wrap to zero. With a step of one the result must widen to 4294967295.

[Core #76](https://github.com/Mega-DOS/Core/issues/76) owns the common caller, Clang cross-check and Q35 observer. Only CC currently runs in the guest. TinyCC runs on the host and sends symbolic assembly to the same guest AS and LD. A successful function test leaves the full linker and compiler choice open.

## Reproduce on arm64 macOS

Prepare the [pinned Core writer](../../README.md#build-the-first-experiment). In a clean Buildchain checkout with Apple Clang 21.0.0, Git, Make and Python 3.9 or newer, run the following. The separate TinyCC tree is an explicit external input.

```sh
git clone --no-checkout https://repo.or.cz/tinycc.git ../tinycc
git -C ../tinycc switch --detach 3d75aa81765c1231b00a54249e3febb3619f0fb0
make -j 3 stream-compiler assembler linker MD_CORE=../Core-cc65
make -j 3 test-stream-compiler test-assembler test-linker MD_CORE=../Core-cc65
make tinycc-trial test-tinycc-trial TINYCC=../tinycc
```

Try the full unit before the extract. The adapter should report the missing fixed-width integer header. The [study](https://github.com/Mega-DOS/Design/blob/ebbb60c41e2af2a5ac2b4278c6ecd5d13a9d00e5/research/compiler-comparison.md) also tests unmodified upstream TinyCC with temporary declarations. That experiment emitted an ELF object requiring `memset`.

```sh
.build/ld-trial/md-tcc ../tinycc/include ../Core-cc65/test/guest/x86_64 < experiments/ld/ld.c
```

The host adapter accepts a single trusted translation unit on standard input and optional include directories. It stages assembly before writing to standard output. Use fresh destinations and discard them on failure. This smaller test should print a local `align` definition and a call from the global entry.

```sh
(grep '^static unsigned align(' experiments/ld/ld.c
 echo 'long program_main(void) { return align(513, 512); }') | .build/ld-trial/md-tcc
```

## What each path does

- [CC](../ccstream/cc.c) reads counted streams. It still stops at LD’s include. It now tracks integer expression widths and up to two argument types, keeps the first argument across a nested second call and emits local names for static definitions.
- [The TinyCC builder](build_tinycc.py) checks the Git revision and works in a temporary local clone. It preserves the preprocessor, C parser, value stack, register allocator and target definitions. [Our hooks](tinycc.c) replace six code generation operations. They emit names and operands directly. The ordinary byte writer raises an error if reached. The driver rejects remaining data sections and never writes a TinyCC object.
- Both backends emit symbolic calls, keep the stack aligned and avoid the red zone. The shared AS encodes the instructions and produces AMD64 COFF with the experimental `MD0-SYSV-LP64-NR` marker. LD supplies the entry stub.

The TinyCC adapter is a bounded experiment on straight-line integer functions with direct calls. It has two eight-byte parameter slots and no spill support. Locals, general casts, branches, global data, inline assembly and untested syntax are outside this trial. It does not provide a general C verifier. It needs a host C library, generated headers, filesystem access and upstream compiler internals. Native stream input, frame sizing, full diagnostics and call and stack records are still open. Neither compiler can rebuild LD yet.

## Source and credits

The original Mega-DOS sources are under the [project license](../../LICENSE). The build uses [TinyCC](https://repo.or.cz/tinycc.git/commit/3d75aa81765c1231b00a54249e3febb3619f0fb0) as a separate input. See its COPYING and individual file notices, including the LGPL-2.1-or-later x86-64 generator by Shinichiro Hamaji based on Fabrice Bellard’s work. Preserve the upstream terms for the combined build. No upstream sources or combined binaries are checked in.

*Co-authored by Mega-DOS contributors and OpenAI Codex.*
