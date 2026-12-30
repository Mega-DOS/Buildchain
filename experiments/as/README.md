# Stage 0 assembler

[AS.EXE](as.c) reads one assembly stream and writes one AMD64 COFF object.
It accepts [handwritten assembly](#try-it) and output from the
[original compiler](../cc65/cc.c), [stream compiler](../ccstream/README.md)
and [TinyCC adapter](../ld-trial/README.md#md-tcc).
[Buildchain #4](https://github.com/Mega-DOS/Buildchain/issues/4) extended
the [first assembler](https://github.com/Mega-DOS/Buildchain/issues/2)
to describe tool-sized programs for [LD](../ld/README.md).

## Try it

Build from the repository root with the [pinned prerequisites](../../README.md#build-the-first-experiment). The [builder](build_as.py) imports the compiler experiment's existing image writer. It checks the Core revision and build inputs, and stages the cross-build and manifest in a temporary directory.

```sh
make assembler test-assembler MD_CORE=../Core-cc65
```

Check the size and SHA-256 of `.build/as/AS.EXE` against `.build/as/manifest.json` before uploading. The manifest also records the source digest, both Git revisions, the Buildchain working tree state and compiler and linker versions. A failed compile or link leaves the existing pair untouched. The builder replaces the manifest last and restores the previous executable if that replacement fails. The two files have no joint atomic rename. Recheck their identities after an interruption.

Upload the executable as `AS`. Start with a complete `ASSEMBLY` buffer, for example the [compiler sample output](../../README.md#run-on-stage-0). Leave that buffer in place. Reserve two new buffers and run the assembler.

```text
create OBJECT 16K
create ASLOG 512
run AS ASSEMBLY OBJECT ASLOG
```

On success, expect exit 0 and `assembled` followed by CRLF in `ASLOG`. As a separate example, this input yields a 159-byte object. After linking with the ordinary entry stub, the program returns 42.

```asm
.text
.globl program_main
program_main:
    movq $42, %rax
    retq
```

Exit 1 indicates a read, assembly or object write failure. The log identifies the first error by one-based line and byte column. A late write failure points to the end of the input. The assembler stages all bytes before writing, so invalid syntax and exhausted tables leave no object bytes. A short destination retains only a prefix. Exit 2 indicates missing stream grants, a bad launch record or a failed diagnostic write. Follow the [monitor's completeness rules](https://github.com/Mega-DOS/Core/blob/3f27616cb67023192c04a1f542a4a729df1b034e/monitor/docs/program.md#which-result-can-another-tool-use). Retry with the original complete input and fresh empty output and log buffers. Each invocation starts with a fresh address space.

## Accepted text

Write one label, directive or instruction per line. Use LF or CRLF, optional final newline, spaces or tabs, and `#` comments. Names are case sensitive and match `[A-Za-z_.][A-Za-z_.0-9]*`. Define a name once on its own line as `name:` before a byte in that section. References may precede definitions. Numeric operands are decimal with an optional sign.

| Syntax | Meaning |
| --- | --- |
| `.role program` | Select the ordinary program profile for [counted objects](../ld/README.md#counted-input-for-the-core-experiment). Put it before every other statement, once. |
| `.text`, `.rdata`, `.data`, `.bss` | Select or reopen a section. An optional `.section` may precede the name. |
| `.globl name`, `.extern name` | Export a definition or declare an undefined reference. Use at most one declaration per name. Undeclared names must resolve locally. |
| `.zero n` | Reserve zeroed bytes in any data section. In `.bss` these occupy no file space. |
| `.stack n` | Request an initial stack in bytes once per object. Use a multiple of 4,096 from 4,096 through 262,144. The declaration leaves the current section unchanged. Omit it for the 16 KiB default. |
| `.byte n` | Emit one byte from 0 through 255 in `.rdata` or `.data`. |
| `.quad n`, `.quad name`, `.quad name+8`, `.quad name-4` | Emit one little-endian value in `.rdata` or `.data`. Constants range from −2⁶³ to 2⁶⁴−1. Symbol addends are signed 64-bit. |

In the table, a register means one of `%rax`, `%rcx`, `%rdx`, `%rbx`, `%rsp`, `%rbp`, `%rsi` and `%rdi`. Additional forms name their registers explicitly. Use signed 32-bit immediates and displacements. Stack slots such as `-8(%rbp)` and `(%rsp)` allow either stack base and an optional displacement. The assembler checks encoding widths. The author owns stack allocation, alignment, calling convention and register preservation.

| Instruction | Operands, source first |
| --- | --- |
| `movq` | Register to register, immediate to register, or a register and a stack slot in either order |
| `movq` for streams | Load `disp(%rbx)` into a register, move an immediate into `%r8` or move `%r8` into a register |
| `notq` | Complement all 64 bits of one register |
| `andq`, `orq` | AND or OR the source register into the destination register |
| `shlq`, `shrq` | Shift a register by an immediate count from `$0` through `$63`, or by `%cl` |
| `leaq` | Load the address of a defined `.rdata`, `.data` or `.bss` label with `name(%rip), register` |
| `movzbq` | Zero-extend a byte register or a byte at `(register)` into a register. A displacement is allowed on `%rbp`, `%rsp` and `%rdi`. |
| `movq`, `movl` | Transfer eight or four bytes between `(%rax)`, `(%rcx)`, `(%rdx)` or `(%rsi)` and a register of the same width |
| `movb` | Store a byte-register source through `(%rax)`, `(%rcx)`, `(%rdx)` or `(%rsi)` |
| `movslq` | Sign-extend a 32-bit register into a 64-bit register |
| `movl` | Copy four bytes between a 32-bit register and `disp(%rbp)` in either direction |
| `movl` | Copy between the 32-bit forms of the eight registers, clearing the destination’s high half |
| `movl` | Load `disp(%rdi)` into `%eax` or `%ecx`, clearing the upper 32 bits |
| `int` | Only `$129`, the Stage 0 stream interrupt |
| `addq`, `subq`, `cmpq` | Register or immediate to register |
| `imulq`, `testq` | Two registers |
| `divl %ecx` | Divide unsigned EDX:EAX by ECX. The quotient goes to EAX and the remainder to EDX. Both compilers clear EDX first. |
| `negq`, `pushq`, `popq` | One register |
| `setl`, `setle`, `setg`, `setge`, `sete`, `setne`, `setb`, `setbe`, `seta`, `setae` | Only `%al` |
| `call`, `callq`, `je`, `jne`, `jb`, `ja`, `jae`, `jbe`, `jl`, `jge`, `jle`, `jg`, `jmp` | One symbol, local or global in `.text` or explicitly external |
| `leave`, `retq`, `ret` | No operands |

The [linker experiment](../ld-trial/README.md#what-each-path-does) uses
`movl %eax, %eax` to keep the low 32 bits of RAX and clear its upper half.
This operation matters when widening an unsigned return value to 64 bits.

[Buildchain #5](https://github.com/Mega-DOS/Buildchain/issues/5) uses `jb` and `ja` for unsigned bounds checks. The stream layer reads launch fields via `%rdi` and saved handles via `%rbx`. Both loads accept an optional displacement. The [counted transfer](https://github.com/Mega-DOS/Core/blob/2fa29f49aa0308d114f37b7d9c7a7b179b4d5266/monitor/docs/program.md#counted-raw-transfers) takes the requested count in `%r8` and returns the actual count there.

## Object and memory limits

The first pass sizes sections and collects symbols and fixups. The second encodes into a preflighted file layout. The file has a zero timestamp, nonempty sections in the order above and one final removable `.mdabi` section. Without a role directive AS preserves the legacy 16 bytes `MD0-SYSV-LP64-NR` for raw single-object links and [reviewed seed tools](https://github.com/Mega-DOS/Buildchain/tree/9ab82c03c4db6270562156b416c1a30329f31939). Reassemble from source for the counted path.

### Assembling ordinary program objects

Begin **each** source with `.role program` as in the [caller and helper](../ld/direct.py). Blank lines and comments may precede it. AS rejects late or repeated requests, other roles and combinations. It requires nonempty code, accepts only its instruction encodings in `.text` and checks sections, symbols, fixups and sizes before writing. Neither a raw byte directive in code nor a user-supplied `.mdabi` section is valid. Handwritten code must still obey the calling convention.

AS writes the following [04 A2](https://github.com/Mega-DOS/Design/blob/main/docs/specs/04-execution-abi.md#identifying-a-native-binary) record with section characteristics `0x00100800` and no symbols or relocations. The 16 additional bytes count toward the object limit. The profile is experimental ABI 0 on AMD64 with LP64, System V without a red zone, program role alone and zero flags and requirements.

```text
4d 65 67 61 2d 44 4f 53  01 00 20 00 00 00 64 86
01 01 01 00 00 00 00 00  00 00 00 00 00 00 00 00
```

AS selects these bytes from the fixed target. It takes no numeric mask or supplied record from source. This experiment checks ordinary object compatibility only. A byte-identical copy cannot authenticate a producer. [Restricted builds](https://github.com/Mega-DOS/Design/blob/main/docs/specs/09-native-tools.md#n3--what-must-pass-before-publication) require separate evidence and are unsupported.

### Stack requests and storage

An explicit `.stack` adds a removable `.mdstack` section immediately before `.mdabi`. Its eight name bytes occupy the entire COFF name field. Use characteristics `0x00100800`, one unsigned little-endian 64-bit byte count and no symbols or relocations in that section. The record costs 40 header bytes and eight payload bytes. [LD consumes it](../ld/README.md#input-and-output) when writing the program header. Omit `.stack` to leave this section out.

Local branches and calls use fixed near displacements resolved in the assembler. RIP-relative data addresses and global or external control transfers leave a zero field and a `REL32` relocation. Pointers retain their signed addend and an `ADDR64` relocation. Symbols appear in order of first mention. Only globals, externals and locals needed by relocations enter the symbol table. Names longer than eight bytes use the string table. The [relocation contract](https://github.com/Mega-DOS/Design/blob/main/docs/specs/09-native-tools.md#amd64-link-time-relocations) assigns final address and range checks to the linker.

Anonymous snippets can assemble with no symbols. Core's checked link rejects such inputs. The ordinary program proof needs an exported `program_main` and the exact symbol inventory accepted by that proof. Unresolved externals require a provider. The [counted LD tests](../ld/README.md#counted-input-for-the-core-experiment) supply it in a separate object.

The assembler reserves 448 KiB for source plus a sentinel, 128 KiB for the complete object, space for 2,048 distinct names of up to 127 bytes each and 4,096 fixups including local branches. The larger source and metadata reservations admit complete bootstrap-tool assembly without increasing the object or payload ceilings. Code and initialized sections are each limited to 128 KiB. The independent `.bss` limit is 768 KiB across all reservations, even when the section is reopened. Raising the source and object limits to fit a larger `.bss` would grow the assembler’s own storage requirements again.

The cross-built AS reserves a 256 KiB stack. The rebuilt AS reserves 16 KiB. For the [ordinary program checks](../ld/README.md#limits-and-checks), Clang’s static frames and calls bound the first at 360 bytes. The emitted frames and calls bound the second at 816 bytes. Both include the entry return slot. These are bounds for these binaries. We did not sample a runtime high-water mark.

Both bootstrap chains used 29,109 source bytes and 175,942 assembly bytes, leaving 302,853 bytes in CC’s arena. The 41,896-byte object produced a 36,864-byte AS with 761,903 bytes of `.bss`, leaving 24,529 bytes under LD’s 768 KiB ceiling. The cross-built AS occupied 15,872 bytes.

## Bootstrap replacement

[`bootstrap.c`](bootstrap.c) is the complete preprocessing-free AS source for
the self-hosting chain. Seed CC translates it to assembly, seed AS assembles
that text and seed LD links the resulting replacement executable. The source
keeps AS's parser, instruction encodings, two-pass layout, relocations and
diagnostics, while packing tokens and operands into integers to stay within
CC's two-record bootstrap dialect.

```sh
make test-bootstrap-assembler MD_CORE=../Core-cc65
```

The native reference test compares the replacement with ordinary AS on the
replacement's own compiler output, the replacement-LD compiler output and a
second program. It checks both encoders against the bytes for `sete %al`
and `movzbq (%rbx), %rax`, and verifies that other byte destinations for
`sete` leave the object empty. It also checks short object and log writes,
malformed input, the 448 KiB assembly input limit, failed reads and a clean
retry. The [capacity checks](../ccstream/README.md#capacity-checks) measure
the space needed to build AS from C.

[Core’s AS trial](https://github.com/Mega-DOS/Core/blob/main/docs/test/self-host-as.md)
runs the rebuilt AS in the guest and uses it to assemble LD. After discarding
seed AS and LD, it builds the second program with the replacements and runs
it. The observer exports copies of intermediates for inspection. Each tool
reads its predecessor’s original guest buffer.

## Verification

[Core’s LD trial](https://github.com/Mega-DOS/Core/blob/main/docs/test/ld-trial.md#run-the-trial)
uses the 12,288-byte assembler from Buildchain `0d0daf1`. Its
[driver](https://github.com/Mega-DOS/Core/blob/main/test/ld_trial.py)
checks the manifest and executable hash before boot. For the older
assembler use the [COPY seed table](../ccstream/README.md#prepare-the-seeds).
The [tool-sized program](../../README.md#check-the-combination-on-q35) and
[first guest assembly](https://github.com/Mega-DOS/Buildchain/blob/10d9426680ef92a399cf477eb96cb45e294a63fa/experiments/as/README.md#verification)
also have their own pins.

The [ordinary host tests](test_as.py) check instruction bytes and whole objects,
stack requests, virtual reservations, range errors and table exhaustion.
They also exercise short writes, retry and failed publication. A
two-object LLD link checks a resolved call and positive and negative
pointer addends. These tests run without a guest.

*Co-authored by Mega-DOS contributors and OpenAI Codex.*
