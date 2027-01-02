"""Named Linux-check witness transported unchanged to the Mega-DOS guest.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
ROOT_NAME = "root.c"
HEADER_NAME = "answer.h"
ROOT = b'#include "answer.h"\nlong program_main(void) { return answer(); }\n'
HEADER = b"long answer(void) { return %s; }\n"
SEED_NAMES = ("GUESTCC", "AS", "LD")


def source_frame(value, *, include=True):
    frame = bytearray(ROOT + b"\x1eH\n")
    if include:
        frame.extend(HEADER_NAME.encode("ascii") + b"\n"
                     + HEADER % str(value).encode("ascii") + b"\x1e")
    return bytes(frame)
