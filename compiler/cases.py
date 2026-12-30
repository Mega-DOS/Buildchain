"""Independent LP64 arithmetic expectations for the native compiler.

See compiler/README.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

# The left and right rows select values and types separately. Small signed
# values keep every sum in signed int range after narrow integer promotions.
TYPES = (
    ("bool", "true", 1),
    ("signed char", "-128", -128),
    ("unsigned char", "255", 255),
    ("short", "-32768", -32768),
    ("unsigned short", "65535", 65535),
    ("int", "-17", -17),
    ("unsigned", "4294967295u", 4294967295),
    ("long", "-4294967295", -4294967295),
    ("unsigned long", "-1", (1 << 64) - 1),
)
# Columns in TYPES order. All five narrow types promote to int on LP64.
# I = int, U = unsigned, L = long, W = unsigned long.
INT_ROW = "IIIIIIULW"
SUM_TYPES = (INT_ROW, INT_ROW, INT_ROW, INT_ROW, INT_ROW, INT_ROW,
             "UUUUUUULW", "LLLLLLLLW", "WWWWWWWWW")
SPELLING = dict(I="int", U="unsigned", L="long", W="unsigned long")


def pairs():
    for i, (left, x, a) in enumerate(TYPES):
        for j, (right, y, b) in enumerate(TYPES):
            kind = SUM_TYPES[i][j]
            value = a + b
            if kind == "U":
                value %= 1 << 32
            if kind == "W":
                value %= 1 << 64
                if value >= 1 << 63:
                    value -= 1 << 64
            source = (f"static {left} left(void) {{ return {x}; }}\n"
                      f"static {right} right(void) {{ return {y}; }}\n"
                      "long program_main(void) { return left() + right(); }\n")
            yield f"pair-{i}-{j}", source.encode(), SPELLING[kind], value
