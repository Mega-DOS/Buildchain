# Follow one C call into an AMD64 object

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

Use the [two arithmetic inputs](README.md#request-ordinary-program-objects)
with the exact line breaks in [ordinary.py](ordinary.py). The caller is
99 bytes. Byte offsets start at zero and include the role request.

## From tokens to resolved operations

For this single file the [lexer](parts/tokens.inc) reads tokens in
source order, skipping comments and whitespace. The front end compares identifier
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

`make compiler-host` builds the ordinary entry directly and
`make test-compiler-entry` checks included-part edit pickup. The full
`make test-compiler MD_CORE=../Core-cc65` run also builds the host-only
[inspection program](check_ir.c) with the ordinary `cc.c` entry. It checks
both signatures and all six rows, then overwrites just the source prefix
before calling `generate`. The [test](test_compiler.py) compares the assembly
and function evidence with a normal translation. Its separate Stage 0 stream
build uses the pinned joined-source compatibility bridge described in the
[compiler source guide](README.md#assemble-the-compiler-source).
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

## Carry several arguments

The [parameter parser](parts/parameters.inc) packs up to five type
bytes into the existing 64-bit signature word. The first parameter
occupies the low byte. Unused bytes are zero. Integer aliases resolve
to their canonical types. Codes 11–26 select structure tags by index.
A pointer adds 32 and a const pointee adds another 64. Codes 128–143
select enum tags. The parser maps those to `U32` at value boundaries,
including parameter loads, guarded returns and calls. Two tags with
the same layout stay distinct. Redeclaration compares the result
and the entire word, including argument order and pointee qualifiers.
Names borrow the original input only during the current declaration or
definition. Named parameters occupy the first local slots in order.

For one operand the CALL row keeps its existing index. Each additional
operand adds a comma row. Its `arg` points to the preceding list, its
`right` to the new operand and its `other` to the position, starting
at two. The fifth operand must already have the required immediate
value. A CALL points to the last row. The emitter walks back through
the list, saving arguments four through two in fixed slots before
evaluating argument one. Only then does it populate the remaining
registers. A nested call can overwrite all volatile registers without
losing an earlier computed value.

### Pass two unsigned fields

The [parameter checker](parts/parameters.inc) accepts a compound literal
only at an argument position with a matching complete tag. The record
must have exactly two `unsigned int` members. The `{` row holds the tag
type and the byte offset of the opening parenthesis. Its `arg` and
`right` columns hold the two 32-bit magnitudes directly. Neither column
names another row. This fits the existing IR and adds no array.

On AMD64 `lower` shifts the zero-extended second word left by 32 bits,
saves it in RCX and adds the zero-extended first word. The result fills
one INTEGER slot. In [`clear_grid`](style.py), CC spills this value to
`-16(%rbp)`, reloads the screen from `-8(%rbp)` into RDI and sets RSI
from the spill. The call displacement at text byte 55 has a REL32 to
`tui_clear`. The following instruction loads 73 into RAX.

Calls with result `NONE` are statements. The parser accepts one such
call followed by a semicolon, and rejects a void result in any value
position, including another call's arguments. The statement pass lowers
each void call once in source order.

## Follow a static address

In the [storage client](storage.py), `odd` occupies byte zero of BSS.
The cell array starts at 4 and ends at 24,004. The screen starts at
24,008. Each reservation emits explicit padding where needed and one
local label. The object table at word 336 stores the original spelling
offset, structure tag index, extent and definition flag. An extent of
zero denotes one scalar. A compatible redeclaration reuses the first row.

The [address parser](parts/storage.inc) turns array decay, a scalar
address or a checked element address into an `&` row with the tagged
pointer type. Its `arg` holds the object row and `right` the byte offset.
The emitter derives the local label from the row number. For
`&grid[1999]` it loads the address of `.B1` relative to RIP, then adds
23,988. AS records a REL32 reference to a local BSS symbol. LD resolves
the displacement to the array's first byte. The test checks all six
linked addresses against their intended section offsets.

The arrow token has value 128, outside the accepted input alphabet.
An integer field reference becomes a `>` row with the parameter slot
in `arg`, the field displacement in `right` and its resolved width and
signedness in the type. A `.` statement holds a converted value and
the destination field row. After computing the value in RAX, the emitter
reloads the base pointer into RCX from its fixed slot, adds the field
offset and stores four or eight bytes. No transient pointer must survive
a nested call. A `!` row tests its operand and produces an int zero or one.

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
- The [file index](parts/headers.inc) borrows names and contents from
  the same immutable input. Each entered header saves one parent row and
  cursor until EOF. An active header cannot be entered again. Its once
  flag and all typedefs survive the return to the parent. A fresh stream
  starts with empty tables and reinitializes each row before use.
- The [record table](parts/records.inc) keeps a tag, a range of members,
  byte size and alignment for each structure or enum. Structure fields
  retain the name, offset and type, including pointer and base
  qualification. Fields use codes 11–26 for either kind of tag.
  Structure ranges start at word 80 or later. Enum ranges index words
  272–335. Static object rows occupy words 336–399. The low 16 bits of
  each [enumerator](parts/enums.inc) locate its declaration in the
  40,960-byte workspace. The upper bits hold its value, at most 63.
  Each use becomes an `I32` literal at the use site. A layout query
  resolves to one `LITERAL` row with type `U64`, the operator's physical
  byte and the computed value. Lowering needs no tag or member lookup.
- `body[0]` owns the current signature index, parameter count,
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

The [seed assembly check](workspace_host.py) accounts for every zero-filled
object. Static object support adds 512 bytes for 16 rows and eight bytes
for the count and BSS cursor, increasing the total from 55,318 to 55,838
bytes. The generated program owns the declared BSS. CC keeps only the
table entries and the emitted directives. Eighteen named lexical and IR
opcode words add 72 bytes, for 55,910 bytes of zero-filled compiler storage.
The initialized translation
record occupies another 48 bytes, including the role request and padding.
The following measurements use the unpadded 144-file
[inventory](README.md#compile-beyond-8-kib).

| Storage | Reserved bytes | Live use |
| --- | ---: | --- |
| Source and staged assembly together | 40,960 | 11,089 + 22,882 = 33,971 bytes at completion |
| Diagnostics | 4,096 | 1,664 bytes at delivery |
| Compound-token and typed-operation codes | 72 | Eighteen 32-bit words set at translation entry |
| Decimal scratch, length, used, logged, error and bad offset | 34 | Ten digit slots, four counters and one pointer |
| Lexer | 20 | One token, two offsets, magnitude and type. Spelling borrows the input |
| File bounds, line position, row, header and visit counts | 24 | Six 32-bit words |
| File index and saved cursors | 432 | Main row and eight optional headers, six 64-bit words each |
| Integer typedefs | 260 | One count plus 16 spelling and type pairs |
| Tags, fields and constants | 2,700 | Three counts, 16 five-word tags, 64 three-word fields and 64 one-word enumerators |
| Static objects | 520 | Two counters and 16 four-word rows in the same wide array |
| Signatures and spellings | 2,048 | 13 of 31 usable rows, 64 bytes per row |
| Function record and recursion depth | 32 | One 28-byte record and one counter |
| Local names, base slots, widths, types and readiness | 360 | One local and one value slot, 40 bytes |
| Typed IR | 4,352 | 64 of 127 usable rows, 2,176 bytes at peak |
| **Total zero-filled storage** | **55,910** | Named objects; the COFF `.bss` adds 12 alignment bytes |

The [direct host probe](check_ir.c) checks all twelve directory functions
before release and the final sum separately. The latter uses 23 rows and
no local slots. Each IR row uses two byte tags and four 64-bit words.
Row zero stays reserved in the IR, signature and local tables. The IR peak
precedes the last assembly byte. Adding those high-water marks would
overstate simultaneous use. At exact fit the entire 40,960-byte workspace
is live even though many table slots remain unused.

The [header client](README.md#read-supplied-headers) uses three file
rows, two header visits, two aliases and three functions. A second
include of the row helper costs no visit. Its 369-byte stream plus 910
assembly bytes leaves 39,681 shared bytes. The log uses 362 bytes and
peak IR is nine rows. AS produces a 334-byte object. LD produces a
1,024-byte executable. The deepest fixed path uses 80 bytes, 32 for
the entry and 48 for the column helper, with a 16 KiB stack reservation.
The refused public case uses four file rows, three visits and three
aliases. All names, separators and header bytes count toward its
4,647-byte stream.

The [record client](README.md#measure-a-record) uses five tags and
sixteen fields. Its 1,666-byte input and 1,568-byte assembly leave
37,726 bytes free. The log occupies 147 bytes. Peak IR is 57 rows.
The object occupies 544 bytes and the executable 1,024 bytes. The entry's
80-byte frame, return address and saved RBP cost 96 bytes.

The [public function caller](README.md#pass-record-pointers) uses
1,888 stream bytes with the prefix or 3,783 with the full header.
Both use 460 assembly bytes, 266 log bytes and ten IR rows.
AS produces 265 bytes of COFF with one external reference. The caller
uses 64 stack bytes including the saved frame pointer and return
address. Its self-contained companion uses 2,203 stream bytes, 1,949
assembly bytes, 553 log bytes and 21 IR rows. Its 546-byte object
links to a 1,024-byte image. The deepest path uses 192 bytes through
`program_main`, `grid` and `measure` (32 + 64 + 96).
Parameter support adds no zero-filled storage or wide array.

The [full enum client](README.md#use-the-complete-public-header) uses
11 tags, 32 fields and 35 constants, or 1,500 bytes including the three
counts. It uses 14 signatures including its own two definitions.
The 4,161-byte input and 2,057-byte assembly leave 34,742 shared bytes.
The log occupies 297 bytes. Peak IR is 37 rows. The 578-byte object
links to a 1,024-byte image. The deepest path uses 160 bytes through
`program_main` and `choose` (128 + 32).

The [storage client](README.md#allocate-static-record-storage) uses
12 tags, 33 fields, 35 constants and three objects. These occupy 1,668
bytes including the counters. The 4,329-byte stream and 2,312-byte
assembly leave 34,319 bytes free. It uses 15 signatures, 31 peak IR
rows and 405 log bytes. The 739-byte object links to a 1,536-byte PE
with 24,040 bytes of BSS. The deepest path uses 128 bytes through
`program_main` and `inspect` (48 + 80). Its launch costs 13 frames.
The separate `tui_init` caller uses 4,149 stream bytes, 711 assembly
bytes, 361 log bytes, 19 peak IR rows and 48 caller stack bytes. Its
468-byte object reserves 24,032 bytes of BSS.

The [first clear and wrapper](README.md#call-a-void-function) have these
costs. Caller stack includes the return address and saved RBP. The
reference executable adds 32 entry bytes and an eight-byte return
address for the leaf, reaching 72 bytes including the wrapper. Its
1,024-byte PE requests 16 KiB of stack and costs seven frames.

| Caller | Stream | Assembly | Shared bytes left | Peak IR rows | COFF | Caller stack |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| CHARMAP through `tui_clear` plus test return | 4,138 | 802 | 36,020 | 21 | 492 | 48 |
| `clear_grid` | 3,770 | 357 | 36,833 | 6 | 255 | 32 |

NATIVE occupies seventeen code pages, two read-only pages, one initialized
writable page and fourteen zero-filled pages. The 40 KiB array starts
80 bytes into BSS, so it touches eleven of those pages at exact fit.
A launch record, four committed stack pages and one leaf table bring
the launch to 40 physical pages. The guard and PE header have no frame.
The [stack check](README.md#measure-the-compiler-stack) covers the
compiler's own 4,032-byte bound. The generated programs reserve 16 KiB
each and use fixed call paths of 208 bytes for eight directories and
240 bytes for twelve, including returns and saved frame pointers.

The monitor holds source, tool images, logs and destinations separately.
For each command the guest observer adds its reservation peak to the
occupied 4 KiB pages in the monitor's 2 MiB buffer pool. The pool already
belongs to the monitor image. Do not charge it again against free frames.
No job commitment or paging service participates. Returning the function
or stream storage to the compiler leaves the launch charge intact until
process exit.

These Q35 measurements cover the [previous header compiler](https://github.com/Mega-DOS/Buildchain/commit/81e5f74962bfd86f3ac1877b03719457f6e79404).
Use each new run's command records for the larger image and input.

| Previous simultaneous use on Q35 | Process frames | Occupied buffer pages | Total pages |
| --- | ---: | ---: | ---: |
| Stage 0 CC building NATIVE | 204 | 142 | 346 |
| Stage 0 AS building NATIVE | 247 | 164 | 411 |
| Stage 0 LD building NATIVE | 138 | 76 | 214 |
| NATIVE compiling the header client | 31 | 41 | 72 |
| NATIVE refusing the public structure with earlier products retained | 31 | 54 | 85 |
| NATIVE retrying the header client | 31 | 53 | 84 |
| Running the new header client beside the saved one | 7 | 47 | 54 |
| NATIVE compiling 8,191 or 8,192 bytes | 31 | 42 | 73 |
| NATIVE compiling 8,193 or 11,089 bytes | 31 | 43 | 74 |
| NATIVE at exact fit | 31 | 45 | 76 |
| NATIVE refusing the 40,961-byte source with prior products retained | 31 | 63 | 94 |
| NATIVE retry with prior products retained | 31 | 57 | 88 |
| AS on the retry | 247 | 56 | 303 |
| LD on the retry | 138 | 52 | 190 |
| Running the new program beside the saved one | 8 | 47 | 55 |

The extra page at 8,193 is the monitor's input buffer. The workspace
and header exercises each peak at 303 pages during assembly. Building the compiler
itself separately peaks at 411. The deliberate stack pressure control
temporarily holds every free frame and is excluded from both figures.
Each boot returns to 30,360 free frames, zero owned and empty buffers.

Building the current source uses seven of eight Stage 0 byte-array entries,
including the reserved-word table. All sixteen wide-array
entries and all 32 enum slots are occupied. Check these limits before
adding storage. They apply separately from the seed arena.
