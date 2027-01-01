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
one. A separate observed link checks the label arguments before clipping,
the cursor, all 2,000 cells and the record copies.

## Test both limits

The [capacity fixture](charmap_capacity.c) calls the real client three
times. It forwards the original 2,000-cell capacity, reduces it to 1,999
for the second call and restores it for the third. The library must refuse
the short destination. The client must return −1 with its previous cells
and screen descriptor intact. The retry must reproduce the frame.

On Linux the test also sets the child process file size limit to one
byte below the measured executable size. A linker can return zero after
a short write. The checker rejects an incomplete file, removes execute
permission from any retained partial output and never runs it. The retry
must fit exactly and match the working bytes. Missing, duplicate and
foreign providers also use fresh destinations. Both saved programs must
remain unchanged and runnable after each refusal.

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
