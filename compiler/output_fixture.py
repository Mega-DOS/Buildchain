"""Complete compiler text-helper fixture shared by native and Linux checks.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
from pathlib import Path


HERE = Path(__file__).resolve().parent


def output_helpers():
    source = (HERE / "parts" / "streams.inc").read_bytes()
    begin = source.index(b"static void text")
    end = source.index(b"\n\nstatic void decimal", begin)
    return source[begin:end] + b"\n"


INTERFACE = (b"long write_byte(long);\nlong write_log_byte(long);\n"
             b"static void put(unsigned c, bool log) {\n"
             b"long status = log ? write_log_byte(c) : write_byte(c);\n}\n"
             + output_helpers())

PROGRAM = (b"long stream_main(void) {\n"
           b"unsigned char edge[2];\n"
           b"edge[0] = 91;\nedge[1] = 93;\n"
           b"put(edge[0], false);\n"
           b"emit(\"line\\nquote=\\\" slash=\\\\\");\n"
           b"emit(\"\");\n"
           b"emit(\"stop\\0NOT-EMITTED\");\n"
           b"put(edge[1], false);\n"
           b"report(\"diagnostic\\tstream\\r\\n\");\n"
           b"return 0;\n}\n")

# The role marker is understood by native AS/LD and removed by the ELF adapter.
SOURCE = b"#pragma megados role program\n" + INTERFACE + PROGRAM

