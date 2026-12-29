# Stage 0 assembler

[AS.EXE](as.c) reads one assembly stream and writes one AMD64 COFF object. Use it with the [archived compiler](../cc65/cc.c) or hand-written AT&T syntax. It runs as an ordinary x86-64 program with zero arguments. [Buildchain #4](https://github.com/Mega-DOS/Buildchain/issues/4) extends the [first assembler](https://github.com/Mega-DOS/Buildchain/issues/2) to describe tool-sized programs for [LD](../ld/README.md).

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
| `.text`, `.rdata`, `.data`, `.bss` | Select or reopen a section. An optional `.section` may precede the name. |
| `.globl name`, `.extern name` | Export a definition or declare an undefined reference. Use at most one declaration per name. Undeclared names must resolve locally. |
| `.zero n` | Reserve zeroed bytes in any data section. In `.bss` these occupy no file space. |
| `.stack n` | Request an initial stack in bytes once per object. Use a multiple of 4,096 from 4,096 through 262,144. The declaration leaves the current section unchanged. Omit it for the 16 KiB default. |
| `.quad n`, `.quad name`, `.quad name+8`, `.quad name-4` | Emit one little-endian value in `.rdata` or `.data`. Constants range from −2⁶³ to 2⁶⁴−1. Symbol addends are signed 64-bit. |

In the table, a register means one of `%rax`, `%rcx`, `%rdx`, `%rbx`, `%rsp`, `%rbp`, `%rsi` and `%rdi`. Additional forms name their registers explicitly. Use signed 32-bit immediates and displacements. Stack slots such as `-8(%rbp)` and `(%rsp)` allow either stack base and an optional displacement. The assembler checks encoding widths. The author owns stack allocation, alignment, calling convention and register preservation.

| Instruction | Operands, source first |
| --- | --- |
| `movq` | Register to register, immediate to register, or a register and a stack slot in either order |
| `movq` for streams | Load `disp(%rbx)` into a register, move an immediate into `%r8` or move `%r8` into a register |
| `notq`, `andq` | Complement one register or AND two registers |
| `movl` | Copy between the 32-bit forms of the eight registers, clearing the destination’s high half |
| `movl` | Load `disp(%rdi)` into `%eax` or `%ecx`, clearing the upper 32 bits |
| `int` | Only `$129`, the Stage 0 stream interrupt |
| `addq`, `subq`, `cmpq` | Register or immediate to register |
| `imulq`, `testq` | Two registers |
| `negq`, `pushq`, `popq` | One register |
| `setl`, `movzbq` | `setl %al` or `movzbq %al, register` |
| `call`, `callq`, `je`, `jne`, `jb`, `ja`, `jmp` | One symbol, local or global in `.text` or explicitly external |
| `leave`, `retq`, `ret` | No operands |

[Buildchain #5](https://github.com/Mega-DOS/Buildchain/issues/5) uses `jb` and `ja` for unsigned bounds checks. The stream layer reads launch fields via `%rdi` and saved handles via `%rbx`. Both loads accept an optional displacement. The [counted transfer](https://github.com/Mega-DOS/Core/blob/2fa29f49aa0308d114f37b7d9c7a7b179b4d5266/monitor/docs/program.md#counted-raw-transfers) takes the requested count in `%r8` and returns the actual count there.

## Object and memory limits

The first pass sizes sections and collects symbols and fixups. The second encodes into a preflighted file layout. The file has a zero timestamp, nonempty sections in the order above and one removable `.mdabi` section containing exactly `MD0-SYSV-LP64-NR`. This provisional 16-byte record follows [Core ABI 0](https://github.com/Mega-DOS/Core/blob/ac82d547e7a8ab3bd1ab0c38ef29e6761cb0c3ab/tools/build/x86_native.py). [Design #23](https://github.com/Mega-DOS/Design/issues/23) tracks its replacement.

An explicit `.stack` adds a removable `.mdstack` section immediately before `.mdabi`. Its eight name bytes occupy the entire COFF name field. Use characteristics `0x00100800`, one unsigned little-endian 64-bit byte count and no symbols or relocations in that section. The record costs 40 header bytes and eight payload bytes. [LD consumes it](../ld/README.md#input-and-output) when writing the program header. Without a declaration the earlier object layout is unchanged.

Local branches and calls use fixed near displacements resolved in the assembler. Global and external control transfers leave a zero field and a `REL32` relocation. Pointers retain their signed addend and an `ADDR64` relocation. Symbols appear in order of first mention. Only globals, externals and locals needed by pointer relocations enter the symbol table. Names longer than eight bytes use the string table. The [relocation contract](https://github.com/Mega-DOS/Design/blob/main/docs/specs/09-native-tools.md#amd64-link-time-relocations) assigns final address and range checks to the linker.

Anonymous snippets can assemble with no symbols. Core's checked link rejects such inputs. The ordinary program proof needs an exported `program_main` and the exact symbol inventory accepted by that proof. Unresolved externals require a provider and are tested separately with two objects on the host.

The assembler reserves 128 KiB for source plus a sentinel, 128 KiB for the complete object, space for 256 distinct names of up to 127 bytes each and 1,024 fixups including local branches. Code and initialized sections are each limited to 128 KiB. The independent `.bss` limit is 512 KiB across all reservations, even when the section is reopened. Raising the source and object limits to fit a larger `.bss` would grow the assembler’s own storage requirements again.

AS itself reserves a 256 KiB stack. The reference executable has a 300 KiB virtual image extent including its header. Actual stack high-water usage remains unmeasured.

## Verification

On arm64 macOS with Apple Clang 21.0.0 and LLD 19.1.7 from Zig 0.14.1, two builds produced the same 11,264 bytes. The executable SHA-256 was `85e0e365c416700fc5d7f761bd766efdb54cf025f57d0e8d4148a20bcabed3f7`. The [host tests](test_as.py) exercise the actual program with counted streams, independent instruction and whole-object fixtures, Core's native object checks, stack declarations, virtual reservations, range errors, table exhaustion, short writes, clean retry and failed publication. A two-object LLD link checks the resolved call and positive and negative pointer addends. The pinned build checkout predates Core's checked link for compiler output.

[Core #75](https://github.com/Mega-DOS/Core/issues/75) checks the stream compiler with this assembler on Q35. Keep the earlier revisions for [Core #74](https://github.com/Mega-DOS/Buildchain/blob/0e117ef5da4486f08b205a871906658f6d2e53fb/README.md#check-the-combination-on-q35) and [Core #72](https://github.com/Mega-DOS/Buildchain/blob/10d9426680ef92a399cf477eb96cb45e294a63fa/experiments/as/README.md#verification). The host tests here exercise neither Q35 nor physical hardware.

*Co-authored by Mega-DOS contributors and OpenAI Codex.*
