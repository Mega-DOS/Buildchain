# Compiler profile decision

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

Status: accepted for Buildchain #38.

## Context

The reviewed base compiler is one 72,519-byte Stage 0 source. Its 413,938-byte
assembly consumes 486,457 of the fixed 507,904-byte predecessor arena, leaving
21,447 bytes. Adding the scanner's structured control, scalar/static-byte
storage and lowerings to that same composition measured 541,085 live bytes.
The native predecessor already reserves the rest of its 768 KiB bound for its
stack, so raising the arena is not a valid implementation of #38.

Linux needs the full language now; a full guest compiler is later work. A
scanner-only fork would make the evidence unrepresentative of production CC.

## Decision

Keep two explicit ordered compositions behind one selection in [`cc.c`](cc.c):

- [`parts/order`](parts/order) is the independently bootstrappable base. Its
  source, assembly, object, image, arena and stack identities remain pinned.
- [`full/order`](full/order) is the deterministic full composition. Each row
  says `shared` or `full`; `full_parts.py` verifies its bytes and digest.
- `profile_base.h` selects the base modules. `profile_full.h` selects the full
  modules and a capacity adapter. Linux defines `CC_HOSTED`.
- `CC_FULL_GUEST` is a named, rejected seam until Buildchain #43/#44 supply a
  separately reviewed capacity adapter. Buildchain #41 targets
  full-hosted-to-full-hosted self-compilation.

The profiles share the byte-identical header/file model, name/signature table,
integer rules, enumeration model, parameter rules and translation lifecycle.
They deliberately pair only modules whose behavior differs: stream ownership,
tokens, IR lifecycle, record/object state, locals, storage, statements, parser,
AMD64 lowering and frame accounting.

## Common contract

Paired modules must preserve these interfaces:

- Token offsets always refer to physical source bytes. Compound token objects
  are initialized once and reset with the translation.
- Typed IR uses the common `op`, `type`, `origin`, `arg`, `right` and `other`
  rows. Full structured rows carry their own branch labels and loop opener
  identity; lowering never recovers nesting from an implicit current loop.
- Record base types remain canonical (`U64 + 1 + tag`). The storage module owns
  object type/extent/layout plus scalar and dynamic-byte loads/stores. Clients
  do not index object metadata directly.
- A block restores its lexical local mark. Function and translation release
  reset scope depth, control depth, node rows, objects and all existing state.
- The native AS dialect, counted streams, role marker, saved-output behavior and
  SysV calling convention are identical. Full scanner assembly must pass both
  GNU and native AS/LD.

`test_source_entry.py` compiles a shared corpus with both profiles and requires
identical assembly and diagnostics. Full-only Linux tests then cover nested
loops, inner `continue`, lexical reuse, exact control depth and the production
scanner.

## Small paired modules

`tokens.inc`, `nodes.inc` and `functions.inc` have small textual deltas but
semantic ownership: the full token set adds `!=`, node release owns the two new
depth counters, and frame accounting owns the dynamic-byte spill. Splitting
those function bodies into include fragments would make neither variant a
coherent C module and would scatter profile conditionals through shared code.
They remain explicit paired variants, guarded by the deterministic manifests
and differential corpus. Byte-identical modules are never copied into `full/`.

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

The future full guest work must implement the named adapter seam; it must not
replace `parts/order`, silently select full behavior for Stage 0, or create a
third scanner/parser/emitter fork.
