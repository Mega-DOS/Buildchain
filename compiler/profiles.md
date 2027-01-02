# Compiler profile decision

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

Status: accepted for Buildchain #38 and extended for Buildchain #43.

Buildchain #39 extends only the full profile with the production expression
fixture, typed address IR and translation-final static-linkage check. It does
not change this decision or the byte-pinned base profile.

## Context

The reviewed base compiler is one 72,519-byte Stage 0 source. Its 413,938-byte
assembly consumes 486,457 of the fixed 507,904-byte predecessor arena, leaving
21,447 bytes. Adding the scanner's structured control, scalar/static-byte
storage and lowerings to that same composition measured 541,085 live bytes.
The native predecessor already reserves the rest of its 768 KiB bound for its
stack, so raising the arena is not a valid implementation of #38.

Linux and the cross-built Mega-DOS compiler need the same full language. A
scanner-only fork would make the evidence unrepresentative of production CC.

## Decision

Keep two explicit ordered compositions behind one selection in [`cc.c`](cc.c):

- [`parts/order`](parts/order) is the independently bootstrappable base. Its
  source, assembly, object, image, arena and stack identities remain pinned.
- [`full/order`](full/order) is the deterministic full composition. Each row
  says `shared` or `full`; `full_parts.py` verifies its bytes and digest.
- `profile_base.h` selects the base modules. `profile_full.h` selects the full
  modules and a capacity adapter. Linux defines `CC_HOSTED`.
- `CC_FULL_GUEST` selects the separately reviewed `guest_limits.h` adapter:
  1 MiB workspace, 768 KiB assembly, 64 KiB diagnostics, 256 functions,
  1,024 nodes, depth 24, 128 objects and 8 MiB static storage. It reuses the
  full modules and bounded state/output owners; it does not select hosted entry
  behavior. Buildchain #43 cross-builds that profile from the exact Linux
  fixed-point closure. Buildchain #44 owns the larger on-box AS/LD and buffer
  capacities needed to reproduce the compiler itself in the guest.

The profiles share the byte-identical integer rules. The full profile owns
the file and header model, preprocessing, name and signature tables,
enumeration and parameter rules, stream ownership, tokens, IR lifecycle,
record and object state, locals, storage, statements, parser, AMD64
lowering, frame accounting and translation lifecycle.

## Common contract

Paired modules must preserve these interfaces:

- Token offsets always refer to physical source bytes. Compound token objects
  are initialized once and reset with the translation.
- Typed IR uses the common `op`, `type`, `origin`, `arg`, `right` and `other`
  rows. Full structured rows carry their own branch labels and loop opener
  identity; lowering never recovers nesting from an implicit current loop.
- Record base types remain canonical (`U64 + 1 + tag`). The storage module owns
  object type, extent and layout. A full-profile indexed-address row owns its
  typed base expression, converted index and byte scale; U8, U32, U64 and
  record member loads and stores consume that address instead of reconstructing
  it during lowering. Clients do not index object metadata directly.
- A block restores both its lexical-name and active-slot marks while the
  function retains the high-water frame size. Function and translation release
  reset scope depth, control depth, node rows, objects, internal linkage,
  pending static references and all existing state.
- The native AS dialect, counted streams, role marker, saved-output behavior and
  SysV calling convention are identical. Full scanner assembly must pass both
  GNU and native AS/LD.

`test_source_entry.py` compiles a shared corpus with both profiles and requires
identical assembly and diagnostics. Full-only Linux tests then cover nested
loops, inner `continue`, lexical reuse, exact control depth, the production
scanner and the exact production expression parser.

## Small paired modules

`tokens.inc`, `nodes.inc`, `enums.inc`, `functions.inc` and `translate.inc`
have small textual deltas but
semantic ownership: the full token set adds `!=`, node release owns the two new
depth counters and active-slot mark, full enums own anonymous explicit capacity
values, frame accounting owns address/value spills, and full translation owns
the final unresolved-static check and linkage reset. Splitting those function
bodies into include fragments would make neither variant a coherent C module
and would scatter profile conditionals through shared code. They remain
explicit paired variants, guarded by the deterministic manifests and
differential corpus. Byte-identical modules are never copied into `full/`.

Hosted full defaults remain 32 signature and 32 object rows. The expression
fixture selects its exact minimum of 73 signature and 64 object rows.
Buildchain #41 raises the full local-slot bound to 16 for the directive
parser and keeps the base at eight. Block-scope static arrays consume
object rows. Leaving a scope retires their names and preserves their
storage. The [counted source check](README.md#check-the-compiler-source-with-the-counted-entry)
uses explicitly selected hosted capacities above the driver defaults.

## Merge danger

Buildchain #34 establishes the hosted capacity-adapter pattern and is a real
dependency of this decision. When integrating it, retain one profile selection
and one set of hosted limits/state/output/object-row owners. Do not stack a
second workspace, widen base/native constants, or import #34's scale generator,
wide-enum work and dependency hardening as ad hoc #38 code.

Buildchain #40's hosted scanner shares the inherited block-comment trivia bug.
Its integration must port the full profile's physical LF, CRLF and lone-CR
`line_head` update and both scanner/preprocessor regressions; the byte-pinned
base profile intentionally does not carry that change.

Future guest work must retain this adapter boundary; it must not replace
`parts/order`, silently select full behavior for Stage 0, or create a third
scanner/parser/emitter fork.
