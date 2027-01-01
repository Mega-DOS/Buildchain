# Link the four CHARMAP objects on the host

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

From Buildchain, use the sibling Core checkout with its standalone TUI installer.

```sh
make -C ../Core tui
python3 -B compiler/test_charmap.py --core ../Core
```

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
