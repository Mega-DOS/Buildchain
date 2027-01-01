# Link the four CHARMAP objects on the host

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

From Buildchain, use the sibling Core checkout with its standalone TUI installer.

```sh
make -C ../Core tui
python3 -B compiler/test_charmap.py --core ../Core
```

## Check the installed interface first

Before compiling either client, the [driver](test_charmap.py) compiles
[static assertions](charmap_interface.c) against an isolated byte copy
of the installed header. Both host and freestanding AMD64 Clang check
all 12 function pointer types and all 35 named constants. On these
targets the constants have type `int`. Each of the three enum types is
compatible with `unsigned int`, with size and alignment of four bytes.
An integer could therefore pass a single enum type check. The fixture
also tests that the field or return type rejects a different enum tag.

| LP64 record | Bytes | Alignment | Member offsets in declaration order |
| --- | ---: | ---: | --- |
| tui_items | 16 | 8 | 0, 8 |
| tui_controls | 104 | 8 | 0, 16, 32, 40, 48, 56, 60, 64, 72, 80, 88, 96 |
| tui_event | 24 | 8 | 0, 8 |

Each target must reject private header copies with changed values,
representation, field types, offsets or prototypes. Inspect each
`compile.log` under the printed evidence directory for the named
assertion. The unchanged header must pass again. These are compile-time
references for native CC. They add no calls to the application and
leave native translation and call lowering to separate qualification.

## Link the real clients

The [client test](test_charmap.py) saves a working program linked with
the installed archive. The [direct check](charmap_link.py) extracts just
`tui.o` and `field.o` from that archive. It passes those bytes directly to
the host linker with the same two application objects. The separate
[host entry](check_charmap.c) calls `program_main` and tests all 40
positions with `glyph_column`.

| Consumer | Provider | Required symbols |
| --- | --- | --- |
| Host entry | charmap.o | program_main |
| Host entry and charmap.o | glyph_column.o | glyph_column |
| charmap.o | tui.o | tui_init, tui_clear, tui_label, tui_cursor |
| tui.o | field.o | field_begin, field_edit, field_finish, field_insert, field_next |

The helper and field objects have no imports on the Linux reference host.
Even though the one-glyph path only needs part of the field library,
the whole TUI object contains references from the other controls.

Compare the input symbols and linked definitions with the table. On Linux
the driver also checks the linker's definition and reference records in
`providers.log` and compares the entire direct executable with the saved
one. A separate observed link checks the call sequence, the label
arguments before clipping, the cursor, all 2,000 cells and the record copies.

## Inspect storage at the first call

The [driver](charmap_storage.py) checks that AMD64 Clang passes
`&screen, 80, 25, cells, 2000` to `tui_init`. Both globals must be
private, writable and zero-initialized. Compare `charmap.ll` with
`shifted.ll` in the evidence directory. Adding one cell leaves the
argument types intact but displaces the start by 12 bytes. This case
stops at compilation before any access through the shifted pointer.

| Local object | Bytes | Required type alignment | Observed AMD64 Clang alignment |
| --- | ---: | ---: | ---: |
| screen | 32 | 8 | 8 |
| cells | 24,000 | 4 | 16 |

On Linux, inspect `charmap-amd64.symbols` and `capacity.symbols` for
the local BSS symbols and sizes in the freestanding object and the
host test image. The driver uses `readelf` on Linux to match both
AMD64 object symbols to the same writable, allocated `.bss` section.
See `charmap-amd64.sections` for the section size and alignment. Both
objects must be aligned, disjoint and entirely inside that section.

On Linux the [observer](charmap_capacity.c) wraps the original client
object's import. The driver supplies both symbol offsets from
`program_main` so the observer can identify the real addresses even
if the image moves. Darwin uses a separate caller build with just that
import redirected and checks host IR for sizes omitted by its `nm`.

The observer checks both addresses, alignment, disjoint ranges and the
dimensions and capacity before reading storage. On first use it checks
all 24,032 bytes for zero, writes and reads a pattern, restores zero
and calls the installed library. A dirty last cell, a dirty descriptor
or initialization through a substitute screen can still produce the
right glyph. The observer rejects each. It also rejects a substitute
grid, overlap and a capacity of 2,001.

## Test both limits

The driver rejects a private 1,999-cell allocation (23,988 bytes)
before launching that client. The running observer always uses the
full 2,000-cell allocation (24,000 bytes).

The driver launches the saved observer twice in fresh processes. Each
process calls the client three times on the same objects. Only the first
call starts at zero. The next two must present the saved frame and
descriptor. On the second call the observer reduces the capacity argument
to 1,999 while passing the same array to the library. The client must
return −1 with every byte intact. The third call restores the capacity
to 2,000 and must reproduce the frame.

On Linux the test also sets the child process file size limit to one
byte below the measured executable size. A linker can return zero after
a short write. The checker rejects an incomplete file, removes execute
permission from any retained partial output and never runs it. The retry
must fit exactly and match the working bytes. Missing, duplicate and
foreign providers also use fresh destinations. Both saved programs must
remain unchanged and runnable after each refusal.

## Clear before drawing

At byte 428, [CHARMAP](charmap.c) calls `tui_clear` after successful
initialization. The [host observer](charmap_args.c) checks the same
screen and backing array, both colours and exactly one clear before
`glyph_column(3)`, the label and the cursor. It forwards the valid
call to the installed library and checks cell 167 while still blank.
A wrong clear followed by the right one can produce a perfect final
frame. The private `overwritten` client passes the ordinary check and
fails at the first clear. The original client must pass again.

On System V AMD64, RDI holds `&screen`. The eight-byte `struct tui_style`
has two unsigned 32-bit fields at offsets 0 and 4. They occupy one
INTEGER argument register. On little-endian AMD64, RSI holds
`ink | ((uint64_t)paper << 32)`. Compare the loads before each call in
Clang's freestanding listings.

| Listing | Ink | Paper | RSI |
| --- | --- | --- | --- |
| charmap.s | 0xaabbcc | 0x101020 | 0x0010102000aabbcc |
| overwritten.s, first clear | 0x123456 | 0xabcdef | 0x00abcdef00123456 |

Native CC must accept a void call statement and construct the typed
compound literal by value. Check both register arguments in a separately
assembled callee, return without consuming a result and continue to
the helper. Reject a pointer or a different record in place of the
style. These host and Clang checks leave that native proof open.

### Test the call with an independent callee

On Linux AMD64 the same [driver](test_charmap.py) also runs a separate
[link check](charmap_clear.py). Clang compiles [clear_grid](charmap_clear.c)
against the installed public header. The [assembly witness](charmap_clear.s)
supplies `program_main`, a 32-byte screen object and its own `tui_clear`.
It never draws or dereferences the incoming pointer. The ordinary CHARMAP
links above still use the installed TUI.

The witness requires its screen address in RDI, `0x00abcdef00123456`
in RSI and RSP equal to 8 modulo 16 at callee entry. It records the
call separately and leaves −9 in RAX. The caller must return its own
73. The [Linux entry](charmap_clear_host.s) adds the high registers
outside the AS subset. Together they overwrite all nine volatile integer
registers and check RBX, RBP, R12 through R15 and the restored stack.
The Linux test links a position-independent executable and verifies
that the screen address exceeds 32 bits before calling the witness.
Distinct 64-bit values in RBP and R13 through R15 expose truncation
even when the low halves survive.

| Exit | Meaning |
| ---: | --- |
| 73 | Exactly one correct call and the caller returned 73 |
| 1, 7 | Missing or repeated call |
| 2, 3, 4 | Wrong pointer, packed style or stack alignment |
| 5 | Wrong caller result, including forwarding RAX |
| 6, 8 | Stack or preserved register changed |
| 9 | Screen address too low to test pointer truncation |

Private callers truncate RDI or a saved register to 32 bits. The
driver also checks Clang’s error message for a void return from a
`long` function. An unrelated record return must fail that comparison
even with `void` in the filename. The retry must reproduce all three
objects and the executable byte for byte. Other hosts skip this Linux execution check.

For a native test, prepend the [ordinary program request](README.md#request-ordinary-program-objects)
to the C caller at byte zero and supply the same headers. Assemble its
output and the unchanged witness separately with AS. Link those two
objects with counted LD and require 73 on a fresh launch. Omit the
Linux entry. The ELF test adapts section directives for the host and
does not establish native compilation or execution.

## What remains for native LD

These are host objects. The [native linker](../experiments/ld/README.md#which-objects-can-ld-use)
needs AMD64 COFF from AS with the ordinary program record in every
member. Four objects use every slot in the counted input. LD supplies
the entry prefix itself. The host checker and host startup objects stay
outside that count. Native CC must translate the complete client and its
dependencies, including record pointers, static data, strings and
by-value arguments. Native qualification still requires compatible
installed TUI members, checked resolution and execution, a short native
output stream and a successful retry with the earlier program preserved.
