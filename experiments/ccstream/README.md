# Build a binary COPY on Mega-DOS

[Buildchain #5](https://github.com/Mega-DOS/Buildchain/issues/5) extends the [archived compiler](../cc65/cc.c) in a separate [CC](cc.c). The [COPY source](copy.c) decides which streams it needs, reads a byte, calls a C function to transform it, checks every write and loops until EOF. The function initially returns its argument unchanged.

## Prepare the seeds

Follow the [prerequisites](../../README.md#build-the-first-experiment) to prepare Core at `ac82d547e7a8ab3bd1ab0c38ef29e6761cb0c3ab`. For the original COPY sizes and hashes below, use [Buildchain 629a3e7](https://github.com/Mega-DOS/Buildchain/tree/629a3e7497f09ce7750b04c66dd0ea613ddfbdc8). For [Core #75](https://github.com/Mega-DOS/Core/issues/75), select the Buildchain revision pinned by the integration checkout. Run from the clean Buildchain root.

```sh
make stream-compiler test-stream-compiler assembler test-assembler linker test-linker MD_CORE=../Core-cc65
```

The [shared builder](../guest_tool.py) records both revisions, tool versions, input digest, working tree state, output size and SHA-256 in `manifest.json` beside each executable. Verify each pair before upload. The manifest is published last, with an attempt to restore the previous image on failure. The reference host uses Apple Clang 21.0.0 and Zig 0.14.1 supplying LLD 19.1.7 on arm64 macOS.

| Upload as | Seed | Bytes | SHA-256 |
| --- | --- | ---: | --- |
| CC | `.build/ccstream/CC.EXE` | 16,384 | `41d8a5d056da04b39602dc526b131a3965ae3e237db0b0dab0497da8a864f2e0` |
| AS | `.build/as/AS.EXE` | 11,264 | `85e0e365c416700fc5d7f761bd766efdb54cf025f57d0e8d4148a20bcabed3f7` |
| LD | `.build/ld/LD.EXE` | 8,704 | `62939cb7039081f213eff901d4b29072dc72766c1b90e16790181ac274e93f13` |

## Try the guest build

Start the monitor with the three seeds, `experiments/ccstream/copy.c` uploaded as SOURCE and a four-byte INPUT containing `2F 2F 00 1D`. Leave the outputs in guest memory between commands. Check for exit 0 at each step.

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

For the automated check, keep an integration Core checkout alongside the separate, pinned writer checkout. With the directories named as shown, run from Buildchain.

```sh
make -C ../Core native-copy COMPILER_DIR=../Buildchain/.build/ccstream \
  ASSEMBLER_DIR=../Buildchain/.build/as LINKER_DIR=../Buildchain/.build/ld \
  COPY_SOURCE=../Buildchain/experiments/ccstream/copy.c
```

## How the runtime enters the link

When CC sees a definition of `long stream_main(void)`, it emits its own small assembly routines into the same stream as the translated C. AS makes a single object with the experimental `MD0-SYSV-LP64-NR` marker. The [ordinary linker](../ld/README.md) calls the generated `program_main` with the launch record in RDI and its byte count in RSI. No prebuilt helper object or host processing is needed. A plain `long program_main(void)` instead retains the earlier entry path without stream declarations.

The generated entry checks the [launch record](https://github.com/Mega-DOS/Core/blob/2fa29f49aa0308d114f37b7d9c7a7b179b4d5266/monitor/docs/program.md#counted-raw-transfers) before calling `stream_main`. It accepts zero arguments and at most three grants. Each role and handle must be distinct, each handle nonzero and each view and access right correct. RBX points to three private stack slots indexed by role while C runs. The wrapper restores RBX before returning. The [assembler additions](../as/README.md#accepted-text) support these record reads, unsigned branches and the `int $129` stream call.

Declare only the functions needed, using the forms in [copy.c](copy.c).

| Call | Result |
| --- | --- |
| `have_input()`, `have_output()` | Zero if absent, otherwise the positive local handle |
| `read_byte()` | 0 through 255, −1 on EOF or −2 on error |
| `write_byte(byte)` | 0 on success, 2 on full output or 1 on another error including a value outside 0 through 255 |
| `diagnose("text")` | Best-effort diagnostic statement. CC expands the literal to byte calls that stop on the first loss. |

Each primitive requests one byte, tests the status in RAX and checks the count in R8. This trades throughput for a simple contract with no partial byte to retry. COPY returns 1 on a missing input or output, 2 on a transfer failure and 0 on success. Diagnostics use the separate optional log. The tools themselves require all three grants.

## Limits and verification

Use the [original arithmetic subset](../../README.md#scope) plus braced `if`, a return at the end of any block, line and block comments and the declarations above. A final return is required at function scope. Use ASCII names starting with a letter and no more than 127 characters. The diagnostic literal supports printable ASCII and the escapes `\r`, `\n`, `\\` and `\"`. Use LF or CRLF and no line continuations. Preprocessing, general pointers and strings, arrays, `else` and more than two parameters remain outside this experiment. Avoid signed arithmetic overflow and unbounded recursion.

The [LD trial](../ld-trial/README.md) adds static functions, `long` or `unsigned` results and up to two parameters of either type. The entry and stream declarations retain their original types. Local declarations still require `long`. Unsigned arithmetic wraps at 32 bits. The operators `~` and `&` support integer masks. An unsigned less-than comparison is rejected.

CC permits 32 functions including the stream declarations, 32 locals per function including its parameters, and 64 nested statement and expression levels. Source and generated assembly share 128 KiB. CC stages all assembly before writing. A source error or short output returns 1. A missing grant, malformed launch or lost compiler diagnostic returns 2. Discard incomplete outputs. AS and LD enforce their own limits. CC uses a 256 KiB stack, with samples taken during parsing. The generated program uses the 16 KiB default. Neither figure measures high-water use.

[Host tests](test_cc.py) run CC, AS and LD with counted streams. A [small model](model.py) interprets the emitted text to vary record lengths, grant order, handles and trap responses even on an Arm host. The [assembler tests](../as/test_as.py) check exact instruction bytes. Core #75 tests the linked x86-64 program in the guest. Rebuilding the tools themselves remains future work.

*Co-authored by Mega-DOS contributors and OpenAI Codex.*
