# Follow one C call into an AMD64 object

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

Use the [two arithmetic inputs](README.md#request-ordinary-program-objects)
with the exact line breaks in [ordinary.py](ordinary.py). The caller is
99 bytes. Byte offsets start at zero and include the role request.

## From tokens to resolved operations

The [lexer](parts/tokens.inc) consumes the original bytes once in source
order, skipping comments and whitespace. The front end compares identifier
spans while the input is available. [Signature binding](parts/names.inc)
copies each declared spelling into a 32-byte slot with a one-byte length.
The prototype at byte 34 binds slot 1 to `long helper(long)`. Slot 2
binds the definition of `long program_main(void)` at byte 53.

The [parser](parts/parser.inc) checks the argument count and looks up
the declared types before creating a call. Each [IR row](parts/nodes.inc)
owns a type and a byte offset. An implicit conversion inherits the location
of the value it converts. Binary arithmetic and selection point to the
operator. Arguments, conditional arms and return values use the same
conversion builder.

| Row | Source byte | Operation | Result | Inputs |
| ---: | ---: | --- | --- | --- |
| 1 | 81 | Literal | int | 1 |
| 2 | 92 | Literal | int | 40 |
| 3 | 92 | Convert | long | Row 2 |
| 4 | 85 | Call | long | Row 3 and signature 1 |
| 5 | 81 | Convert | long | Row 1 |
| 6 | 83 | Add | long | Rows 5 and 4 |

Row 6 is the root. Its type already matches the declared result.
[Generation](parts/functions.inc) records the call, emits one
`.extern helper` and reserves 16 bytes. [Lowering](parts/amd64.inc)
saves 1 across the call, places 40 in RDI and emits `call helper`.
Both positive constants already have the right high bits for `long`.
The conversions need no additional instructions.

Run `make test-compiler MD_CORE=../Core-cc65`. The host-only
[inspection program](check_ir.c) includes the freshly joined source,
checks both signatures and all six rows, then overwrites the entire
source buffer before calling `generate`. The [test](test_compiler.py)
compares the assembly and function evidence with a normal translation.
It also assembles those bytes and compares the whole caller object
against an independently constructed COFF record.

For the [guest handoff](README.md#request-ordinary-program-objects),
compile and assemble the caller and helper separately. Collect their
original object buffers in the monitor. After execution, inspect the
241-byte caller and 196-byte helper. The caller's one REL32 at
`.text+30` targets symbol 1, the undefined external `helper`. Its
zero addend becomes −78 in the 1,024-byte PE. Changing only the
increment in the helper changes file byte 550 from 1 to 2 and the
exit word from 42 to 43. Keep the separate Core #92 check on its
[original pins](https://github.com/Mega-DOS/Core/blob/4feeb1390bf4771c88097ef5aa434cc3a6f0e565/test/two_source.py).

## Follow the FILTER call

In [filter.c](filter.c), signature 5 names `transform` at byte 216.
Its parameter and result both have type `unsigned char`. Signature 6
names `stream_main`. The [local table](parts/locals.inc) assigns slots
1 and 2 to `pair` and slot 3 to the signed `long byte`. Each element
has its own initialization state. The loop body can run zero times,
so a first write there establishes a value only until the closing brace.

| Row | Source byte | Operation | Result or target | Inputs |
| ---: | ---: | --- | --- | --- |
| 15–16 | 389, 382 | Read and initialize | Slot 3 | Signature 3 |
| 21–22 | 416, 406 | Compare and enter loop | int condition | −1 and slot 3 as long |
| 23–25 | 444, 444, 434 | Load, narrow and store | Slot 1 | Slot 3 |
| 26 | 478 | Load | unsigned char | Slot 1 |
| 27 | 468 | Call | unsigned char | Row 26 and signature 5 |
| 28 | 458 | Store | Slot 2 | Row 27 |
| 29–31 | 511, 511, 500 | Load, widen and write | long | Slot 2 and signature 4 |
| 34 | 496 | Return on failure | long | Rows 31 and 33 |
| 35–37 | 546, 539, 563 | Read, store and repeat | Slot 3, then row 22 | Signature 3 |

[Statement rows](parts/statements.inc) follow their operands. The
emitter visits each statement in order, lowering only its referenced
expressions. The loop label precedes the condition so each read affects
the next test. The final return uses row 46. The host check clears the
source, cursor and local tables before emission and compares the result
to an uninterrupted translation. See the [FILTER run](filter.md) for
the resulting relocation and program bytes.

## Lifetime and recovery

Stage 0 can initialize one table with a leading character field and one
zero-filled table of unsigned fields. The compiler uses one row of each.
It supports one active translation and one active function. There is no
heap or concurrent entry.

- `unit[0]` owns the request, signature count, export count, next
  label and high-water mark. The input, lexer cursor, signature columns,
  assembly, first error and log remain live for that stream. Each stored
  spelling survives reuse of the function slots. A later definition can
  reuse its prototype's signature until the first emitted import.
- `body[0]` owns the current signature index, formal parameter location,
  local and slot counts, live IR count, expression type and return root.
  Its six parallel IR columns
  are readable from row 1 through that count. Row zero is the immutable
  failure sentinel. Construction initializes every field before reuse.
  Parsing and lowering use the depth counter in turn.
- The [driver](parts/translate.inc) releases the function after each
  prototype, definition or error. It releases the translation on every
  stream exit, including write failures. Release drops lengths and
  ownership. The backing bytes can remain until overwritten. The caller
  publishes only a successful output stream.

The same host process compiles independent inputs in succession. It checks
every result against a fresh invocation, including a missing declaration
that would have resolved in the preceding unit, a reused name with a new
type, a conditional, exhausted IR, short writes and successful retries.

On Q35, [the boundary checks](q35_calls.py) fill 127 rows and compare
the retained and retried 7,084-byte assembly. Requiring a 128th row
for a return conversion fails at byte 42 of the call. A separate argument
conversion runs out at byte 111 after a previous function has emitted
private assembly. Both leave an incomplete destination. AS must refuse it.

## Cost

The six IR columns reserve 4,352 bytes for 128 rows, including the
sentinel. Each row uses two single-byte tags and four 64-bit words.
The four signature columns and counted spellings reserve 2,048 bytes.
The five local columns reserve 360 bytes, including their zero entries.
Two more function counters take eight bytes. The compiler has
51,902 bytes of BSS and 48 bytes of initialized writable
data. Input, assembly and log limits remain 8,192, 32,768 and 4,096 bytes.
The [stack check](README.md#measure-the-compiler-stack) measures NATIVE
separately from the stack used by the two arithmetic functions.

Building this source uses all eight Stage 0 byte-array entries, including
the reserved-word table. Thirteen of its sixteen wide-array entries and
all 32 enum slots are occupied. Check these limits before adding
storage to the compiler. They apply separately from the seed arena.
